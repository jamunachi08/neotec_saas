"""Offline checks for the ready-made KSA tax templates (no bench needed)."""
import os, sys, types

fr = types.ModuleType("frappe")
fr._ = lambda s, *a, **k: s
fr.whitelist = lambda *a, **k: (lambda f: f)
u = types.ModuleType("frappe.utils")
u.cint = lambda x: int(float(x or 0))
u.flt = lambda x, p=None: round(float(x or 0), p) if p is not None else float(x or 0)
fr.utils = u
sys.modules.update({"frappe": fr, "frappe.utils": u})
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from neotec_saas.saas_fatoora.tax_setup import check_template
from neotec_saas.saas_fatoora.tax_templates import ITEM, PURCHASE, SALES, plan, plan_errors

OUT, INP = "Output VAT 15% - NT", "Input VAT 15% - NT"
docs = plan("NT", OUT, INP, cost_center="Main - NT")
by = lambda dt: [d for d in docs if d["doctype"] == dt]
assert len(by("Sales Taxes and Charges Template")) == len(SALES) == 15
assert len(by("Purchase Taxes and Charges Template")) == len(PURCHASE) == 6
assert len(by("Item Tax Template")) == len(ITEM) == 9
assert len({d["name"] for d in docs if d["doctype"] == "Sales Taxes and Charges Template"}) == 15, "duplicate names"
assert plan_errors(docs) == [], plan_errors(docs)

# every sales and item template passes the app's own template checks with no errors or warnings
for d in by("Sales Taxes and Charges Template"):
    v = d["values"]
    rows = [{"account": r["account_head"], "charge_type": r["charge_type"], "rate": r["rate"]} for r in v["taxes"]]
    assert check_template(v["fatoora_tax_category"], v["fatoora_exemption_code"], rows, {OUT}) == [], d["name"]
    assert all(r["cost_center"] == "Main - NT" for r in v["taxes"])
for d in by("Item Tax Template"):
    v = d["values"]
    rows = [{"account": r["tax_type"], "charge_type": None, "rate": r["tax_rate"]} for r in v["taxes"]]
    assert check_template(v["fatoora_tax_category"], v["fatoora_exemption_code"], rows, {OUT}, item_template=True) == [], d["name"]

# exactly one default per kind; the inclusive template includes VAT in the price
assert [d["name"] for d in by("Sales Taxes and Charges Template") if d["default"]] == ["KSA VAT 15% - NT"]
assert [d["name"] for d in by("Purchase Taxes and Charges Template") if d["default"]] == ["KSA Input VAT 15% - NT"]
incl = [d for d in docs if d["name"] == "KSA VAT 15% Inclusive - NT"][0]
assert incl["values"]["taxes"][0]["included_in_print_rate"] == 1

# reverse charge: input VAT added and the same output VAT deducted, net zero to the supplier
rc = [d for d in docs if "Reverse Charge" in d["name"]][0]["values"]["taxes"]
assert [(r["add_deduct_tax"], r["account_head"], r["rate"]) for r in rc] == [("Add", INP, 15), ("Deduct", OUT, 15)]

# export template carries the tax category used by the tax rule
exp = [d for d in docs if d["name"] == "KSA Zero Rated - Export of Goods - NT"][0]["values"]
assert exp["tax_category"] == "KSA Export" and exp["fatoora_exemption_code"] == "VATEX-SA-32"

# a broken plan is caught
bad = [{"name": "x", "values": {"fatoora_tax_category": "Zero rated (Z)", "fatoora_exemption_code": "VATEX-SA-29", "taxes": [{"rate": 0}]}}]
assert plan_errors(bad)
# subsets
assert {d["doctype"] for d in plan("NT", OUT, INP, sales=0, purchase=1, item=0)} == {"Purchase Taxes and Charges Template"}
print("ALL OK")
