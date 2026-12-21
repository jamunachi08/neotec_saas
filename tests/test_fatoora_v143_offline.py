"""Offline checks for v1.4.3: the draft ZATCA check lists every data problem at once."""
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
for n in ("date_diff", "get_datetime", "now_datetime"):
    setattr(u, n, lambda *a, **k: None)
fr.utils = u
STORE = {
    ("Customer", "C-OK"): O(tax_id="300409324100003", customer_primary_address="A-OK", customer_type="Company"),
    ("Customer", "C-BAD"): O(customer_type="Company", tax_id="30040932410003", fatoora_id_scheme="CRN", fatoora_id_number="101061927", customer_primary_address="A-BAD"),
    ("Customer", "C-DE"): O(tax_id="DE123456789", customer_primary_address="A-DE"),
    ("Address", "A-OK"): O(country="Saudi Arabia", address_line1="Al Jamiah St", fatoora_building_no="9553", fatoora_additional_no="2468",
                           fatoora_district="Al Jamiah", city="Riyadh", pincode="12642"),
    ("Address", "A-BAD"): O(country="Saudi Arabia", address_line1="Prince Saad", fatoora_building_no="308", fatoora_additional_no="",
                            fatoora_district="Al Jazeerah", city="Riyadh", pincode="1425"),
    ("Address", "A-DE"): O(country="Germany", address_line1="Main", city="Berlin", pincode="10115"),
}
fr.get_cached_doc = fr.get_doc = lambda dt, n: STORE[(dt, n)]
sys.modules.update({"frappe": fr, "frappe.utils": u})
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from neotec_saas.saas_fatoora.precheck import ERROR, OK, Report, _clean, _data_checks, _verdict

def run(**k):
    rep = Report()
    _data_checks(rep, O(doctype="Sales Invoice", **k))
    return rep

r = run(customer="C-OK")
assert not r.errors and {i["title"] for i in r.items} == {"Customer type for ZATCA", "Customer VAT number", "Customer national address"}, r.items
r = run(customer="C-BAD", is_return=1, fatoora_reason="No Remarks")
titles = {i["title"] for i in r.errors}
assert titles == {"Customer type for ZATCA", "Credit / debit note reason", "Customer VAT number", "Customer ID", "Customer national address"}, titles
addr = [i for i in r.errors if i["title"] == "Customer national address"][0]["detail"]
assert "building number" in addr and "additional number" in addr and "postal code" in addr, addr
assert not run(customer="C-DE").errors, "a foreign customer keeps its own VAT format"
assert not run(customer="C-OK", is_return=1, fatoora_reason="Goods returned damaged").errors
pos = Report(); _data_checks(pos, O(doctype="POS Invoice", customer="C-OK", is_return=1))
assert not pos.errors, "POS returns use the reason from settings"
print("DATA CHECKS OK")

# the same problem found twice is shown once; the verdict counts what is left
rep = Report()
rep.add(ERROR, "A", "Seller ID must be 10 digits"); rep.add(ERROR, "B", "Seller ID must be 10 digits"); rep.add(OK, "C")
out = _verdict({"applies": True}, rep)
assert out["errors"] == 1 and not out["ready"] and len(rep.items) == 2
assert _verdict({"applies": True}, Report())["ready"]
assert not _verdict({"applies": False}, Report())["ready"]
assert _clean("This invoice would be rejected:<ul><li><b>BR-KSA-08</b> x</li><li>y</li></ul>") == "This invoice would be rejected: BR-KSA-08 x; y"
print("VERDICT OK")
print("ALL OK")
