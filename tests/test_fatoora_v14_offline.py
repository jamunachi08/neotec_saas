"""Offline checks for v1.4: VAT return boxes, retention, device choice per cashier, self-billing data checks."""
import os, sys, types

fr = types.ModuleType("frappe")
fr._ = lambda s, *a, **k: s
fr.whitelist = lambda *a, **k: (lambda f: f)
fr._dict = dict
u = types.ModuleType("frappe.utils")
u.cint = lambda x: int(float(x or 0))
u.flt = lambda x, p=None: round(float(x or 0), p) if p is not None else float(x or 0)
for n in ("add_days", "add_to_date", "getdate", "now_datetime", "nowdate", "get_datetime", "get_time"):
    setattr(u, n, lambda *a, **k: None)
fr.utils = u
pw = types.ModuleType("frappe.utils.password")
pw.decrypt = pw.encrypt = lambda x: x
sys.modules.update({"frappe": fr, "frappe.utils": u, "frappe.utils.password": pw})
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from neotec_saas.saas_fatoora.retention import note, split
from neotec_saas.saas_fatoora.scenarios import seller_errors
from neotec_saas.saas_fatoora.utils import pick_device
from neotec_saas.saas_fatoora.vat_return import classify_purchase, classify_sale, compute, line_pct

# ---- sales classification
assert classify_sale(15, None) == 1
assert classify_sale(0, "VATEX-SA-EDU") == 2 and classify_sale(0, "VATEX-SA-HEA") == 2
assert classify_sale(0, "VATEX-SA-35") == 3 and classify_sale(0, "VATEX-SA-34-1") == 3
assert classify_sale(0, "VATEX-SA-32") == 4 and classify_sale(0, "VATEX-SA-33") == 4
assert classify_sale(0, "VATEX-SA-35", export=True) == 4
assert classify_sale(0, "VATEX-SA-29") == 5 and classify_sale(0, "VATEX-SA-30") == 5
assert classify_sale(0, "VATEX-SA-OOS") == "out_of_scope"
assert classify_sale(0, None) == "unclassified" and classify_sale(0, None, export=True) == 4
# ---- purchase classification
assert classify_purchase(15, "S") == 7
assert classify_purchase(15, "S", customs=True) == 8
assert classify_purchase(15, "S", reverse_charge=True) == 9
assert classify_purchase(0, "Z") == 10 and classify_purchase(0, "E") == 11
assert classify_purchase(0, "O") == "out_of_scope" and classify_purchase(0, "") == "unclassified"
# ---- line rate: item template overrides the invoice row
assert line_pct({"VAT - C": 15}, None) == 15
assert line_pct({"VAT - C": 15}, '{"VAT - C": 0}') == 0
assert line_pct({"VAT - C": 15}, '{"Other - C": 5}') == 15

# ---- full return
sales = [
    {"box": 1, "amount": 10000, "vat": 1500},
    {"box": 1, "amount": -1000, "vat": -150, "adjustment": True},     # credit note
    {"box": 2, "amount": 2000, "vat": 0},
    {"box": 3, "amount": 500, "vat": 0},
    {"box": 4, "amount": 3000, "vat": 0},
    {"box": 5, "amount": 700, "vat": 0},
    {"box": "out_of_scope", "amount": 50, "vat": 0},
    {"box": "unclassified", "amount": 20, "vat": 0},
]
purchases = [
    {"box": 7, "amount": 4000, "vat": 600},
    {"box": 8, "amount": 1000, "vat": 150},
    {"box": 9, "amount": 2000, "vat": 300},                           # reverse charge
    {"box": 10, "amount": 100, "vat": 0},
    {"box": 11, "amount": 200, "vat": 0},
    {"box": 7, "amount": -400, "vat": -60, "adjustment": True},       # debit note to supplier
]
r = compute(sales, purchases, corrections=100, carried=250)
b = r["boxes"]
assert b[1] == {"amount": 10000, "adjustment": -1000, "vat": 1650.0}, b[1]  # 1350 sales VAT + 300 reverse charge
assert b[6]["amount"] == 16200 and b[6]["adjustment"] == -1000 and b[6]["vat"] == 1650
assert b[7] == {"amount": 4000, "adjustment": -400, "vat": 540}
assert b[12]["amount"] == 7300 and b[12]["vat"] == 990
assert b[13]["vat"] == 660                       # 1650 - 990
assert b[14]["vat"] == 100 and b[15]["vat"] == 250 and b[16]["vat"] == 510
assert r["info"]["reverse_charge_vat"] == 300 and r["info"]["sales_out_of_scope"] == 50
assert r["info"]["sales_unclassified"] == 20 and r["info"]["unclassified_lines"] == 1
# reverse charge alone is VAT neutral
rc = compute([], [{"box": 9, "amount": 1000, "vat": 150}])["boxes"]
assert rc[13]["vat"] == 0 and rc[1]["vat"] == 150 and rc[9]["vat"] == 150
print("VAT RETURN OK")

# ---- retention
assert split(11500, 10) == (1150.0, 10350.0)
assert split(11500, 0, 500) == (500.0, 11000.0)
assert split(11500) == (0.0, 11500.0)
assert split(100.01, 5) == (5.0, 95.01)
n = note(10, 1150, "SAR", "2027-06-30")
assert "Retention 10% SAR 1,150.00" in n and "2027-06-30" in n and "محتجز" in n
print("RETENTION OK")

# ---- device per cashier
c = [{"name": "EGS-1", "users": ["a@x"]}, {"name": "EGS-2", "users": ["b@x", "c@x"]}, {"name": "EGS-3", "users": []}]
assert pick_device(c, "b@x") == "EGS-2" and pick_device(c, "a@x") == "EGS-1"
assert pick_device(c, "z@x") == "EGS-3" and pick_device(c, None) == "EGS-3"
assert pick_device(c[:2], "z@x") == "EGS-1"       # nobody catches the rest: the oldest device
assert pick_device([{"name": "EGS-9", "users": []}], "a@x") == "EGS-9"
assert pick_device([], "a@x") is None
print("DEVICES OK")

# ---- self-billing supplier data
good = {"name": "مورد", "vat": "300000000000003", "street": "Olaya", "building_no": "1234", "additional_no": "6829", "district": "Olaya", "city": "Riyadh", "postal_code": "12345", "crn": "1010101010"}
assert seller_errors(good) == []
bad = dict(good, vat="123", building_no="12", postal_code="", district="", additional_no="", crn="10101")
errs = seller_errors(bad)
assert len(errs) == 6, errs
assert any("commercial registration" in e for e in seller_errors(dict(good, crn="")))
print("SELF-BILLING OK")
print("ALL OK")
