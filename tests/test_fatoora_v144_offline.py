"""Offline checks for v1.4.4: ZATCA customer type, B2B detection, and why an invoice is not synced."""
import os, sys, types

class O:
    def __init__(self, **k): self.__dict__.update(k)
    def __getattr__(self, n): return None
    def get(self, k, d=None): return self.__dict__.get(k, d)

fr = types.ModuleType("frappe")
fr._ = lambda s, *a, **k: s
fr.whitelist = lambda *a, **k: (lambda f: f)
u = types.ModuleType("frappe.utils")
u.cint = lambda x: int(float(x or 0))
u.flt = lambda x, p=None: round(float(x or 0), p) if p is not None else float(x or 0)
for n in ("get_datetime", "now_datetime", "getdate", "get_time", "nowdate", "add_days", "add_to_date"):
    setattr(u, n, lambda *a, **k: None)
fr.utils = u
CUSTOMERS = {}
fr.get_cached_doc = lambda dt, n: CUSTOMERS[n]
sys.modules.update({"frappe": fr, "frappe.utils": u})
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from neotec_saas.saas_fatoora.ksa_data import FOREIGN, INDIVIDUAL, NON_VAT_BUSINESS, VAT_BUSINESS, customer_errors, infer_buyer_type
from neotec_saas.saas_fatoora.mapper import detect_kind
from neotec_saas.saas_fatoora.syncinfo import messages_text, result_note, waiting_note

# ---- inferring the type when nobody chose one
assert infer_buyer_type("Company", "300409324100003", False) == VAT_BUSINESS
assert infer_buyer_type("Company", "", False) == NON_VAT_BUSINESS
assert infer_buyer_type("Individual", "", False) == INDIVIDUAL
assert infer_buyer_type("Company", "DE123", True) == FOREIGN
# ---- what each type needs, in exact formats
assert customer_errors(VAT_BUSINESS, "300409324100003", None, None) == []
assert customer_errors(VAT_BUSINESS, "", None, None), "a VAT business needs its VAT number"
assert customer_errors(VAT_BUSINESS, "30040932410003", None, None), "14 digits is refused"
assert customer_errors(NON_VAT_BUSINESS, "", "CRN", "1010619271") == []
assert customer_errors(NON_VAT_BUSINESS, "", "CRN", ""), "a non-VAT business needs its CR"
assert customer_errors(NON_VAT_BUSINESS, "", "CRN", "101061927"), "9-digit CR refused"
assert customer_errors(FOREIGN, "DE123456789", None, None) == [] and customer_errors(FOREIGN, "", None, None)
assert customer_errors(INDIVIDUAL, "", None, None) == []
assert customer_errors(INDIVIDUAL, "", "NAT", "2012345678"), "national ID must start with 1"
assert customer_errors(VAT_BUSINESS, "300409324100003", "TIN", "123456789"), "TIN is exactly 10 digits"
print("CUSTOMER TYPES OK")

# ---- B2B or B2C
dev = O(invoice_types="1100", b2b_rule="Customer has VAT number")
CUSTOMERS.update({
    "VATCO": O(fatoora_buyer_type=VAT_BUSINESS, tax_id="300409324100003"),
    "NOVAT": O(fatoora_buyer_type=NON_VAT_BUSINESS, fatoora_id_number="1010619271", customer_type="Company"),
    "PERSON": O(fatoora_buyer_type=INDIVIDUAL),
    "ABROAD": O(fatoora_buyer_type=FOREIGN, tax_id="DE123"),
    "OLD": O(customer_type="Company"),          # saved before v1.4.4, no VAT: old rule
})
k = lambda c, **x: detect_kind(O(customer=c, **x), dev)
assert k("VATCO") == "standard" and k("NOVAT") == "standard" and k("ABROAD") == "standard"
assert k("PERSON") == "simplified" and k("OLD") == "simplified"
assert k("VATCO", fatoora_invoice_type="Simplified") == "simplified", "a hand-set type still wins"
assert detect_kind(O(customer="NOVAT"), O(invoice_types="0100")) == "simplified", "a B2C-only device stays B2C"
print("KIND OK")

# ---- why not synced
paused = waiting_note(False, False, 2, 30, False, True)
assert "paused" in paused
assert "scheduler is off" in waiting_note(True, True, None, 30, False, True)
assert "never run" in waiting_note(True, False, None, 48, False, True)
assert "40 minutes ago" in waiting_note(True, False, 40, 48, False, True)
assert "10-minute batch" in waiting_note(True, False, 3, 4, True, True)
assert "Queued" in waiting_note(True, False, 3, 2, False, True)
assert "Error Log" in waiting_note(True, False, 3, 48, False, True)
msgs = {"errors": [("BR-KSA-08", "Seller ID missing"), ("BR-KSA-44", "Buyer VAT invalid")], "warnings": [("BR-KSA-F-06", "Warning x")]}
assert messages_text(msgs) == "ERROR BR-KSA-08 Seller ID missing\nERROR BR-KSA-44 Buyer VAT invalid\nWARNING BR-KSA-F-06 Warning x"
assert "Rejected by ZATCA with 2 error(s): BR-KSA-08" in result_note("Rejected", 400, msgs)
assert "with 1 warning(s)" in result_note("Reported with Warnings", 202, msgs)
assert "could not be reached" in result_note("Failed", 0, {}, "ConnectionError: timed out", "2026-12-21 16:00:00")
assert "credentials" in result_note("Failed", 401, {})
assert "service had an error" in result_note("Failed", 503, {})
assert "HTTP 400: BR-KSA-08" in result_note("Failed", 400, msgs)
assert result_note("Cleared", 200, {}).startswith("Accepted")
print("SYNC REASONS OK")
print("ALL OK")
