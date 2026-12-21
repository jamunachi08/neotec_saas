"""Offline checks for the monitoring helpers (no bench needed)."""
import datetime, json, os, sys, types

fr = types.ModuleType("frappe")
fr._ = lambda s, *a, **k: s
fr.whitelist = lambda *a, **k: (lambda f: f)
fr._dict = dict
u = types.ModuleType("frappe.utils")
def get_datetime(x): return x if isinstance(x, datetime.datetime) else datetime.datetime.fromisoformat(str(x))
for n in ("add_days", "add_to_date", "getdate", "now_datetime", "nowdate"):
    setattr(u, n, lambda *a, **k: None)
u.get_datetime = get_datetime
u.cint = lambda x: int(float(x or 0))
u.flt = lambda x, p=None: float(x or 0)
fr.utils = u
sys.modules.update({"frappe": fr, "frappe.utils": u})
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from neotec_saas.saas_fatoora.monitor import aggregate_messages, check_chain, hours_left, percentile, result_for
from neotec_saas.saas_fatoora.zatca.api_client import messages

# healthy chain
rows = [{"name": f"F{i}", "icv": i, "pih": f"h{i-1}", "invoice_hash": f"h{i}"} for i in range(1, 6)]
assert check_chain(rows, 5, "h5") == []
# gap, broken link, duplicate, device counter / hash mismatch
bad = rows[:2] + [{"name": "F4", "icv": 4, "pih": "h3", "invoice_hash": "h4"}, {"name": "F5", "icv": 5, "pih": "WRONG", "invoice_hash": "h5"},
       {"name": "F5b", "icv": 5, "pih": "h4", "invoice_hash": "h5b"}]
kinds = sorted(p["type"] for p in check_chain(bad, 7, "zzz"))
assert kinds == ["counter", "device_pih", "duplicate_icv", "gap", "pih_mismatch"], kinds
# Phase 1 rows (no ICV) ignored
assert check_chain([{"name": "P1", "icv": 0}], None, None) == []

# ZATCA response parsing
body = {"validationResults": {"status": "ERROR",
        "errorMessages": [{"type": "ERROR", "code": "BR-KSA-37", "category": "KSA", "message": "The seller address building number must contain 4 digits."}],
        "warningMessages": [{"code": "BR-KSA-08", "message": "Buyer ID missing"}]}}
m = messages(body)
assert m["errors"][0][0] == "BR-KSA-37" and m["warnings"][0][0] == "BR-KSA-08"
assert messages({"errors": [{"code": "Invalid-CSID", "message": "bad token"}]})["errors"] == [("Invalid-CSID", "bad token")]
resp = [("F1", "SINV-1", json.dumps({"http": 400, "body": body}), "2026-12-09 10:00"),
        ("F2", "SINV-2", json.dumps({"http": 400, "body": body}), "2026-12-09 11:00"),
        ("F3", "SINV-3", "not json", "2026-12-09 12:00")]
agg = aggregate_messages(resp)
assert agg[0]["code"] == "BR-KSA-37" and agg[0]["count"] == 2 and agg[0]["sample"] == "SINV-2", agg[0]

# deadline and stats
now = datetime.datetime(2026, 12, 9, 12, 0)
assert hours_left(datetime.datetime(2026, 12, 9, 18, 30), now) == 6.5
assert hours_left(datetime.datetime(2026, 12, 9, 10, 0), now) == -2.0
assert percentile([100, 200, 300, 400, 5000], 95) == 5000 and percentile([], 95) == 0

# API results
ok = {"clearanceStatus": "CLEARED", "validationResults": {"status": "PASS"}}
assert result_for("Clearance", 200, ok, None) == "Cleared"
assert result_for("Reporting", 202, {"reportingStatus": "REPORTED", "validationResults": {"status": "WARNING"}}, None) == "Reported with Warnings"
assert result_for("Clearance", 0, None, "ConnectTimeout") == "Network Error"
assert result_for("Production CSID", 200, {}, None) == "OK"
print("ALL OK")

# client timing + logger, including a network failure
import requests
from neotec_saas.saas_fatoora.zatca import api_client
calls = []
class R:
    status_code = 202; content = b"x"
    def json(self): return {"reportingStatus": "REPORTED", "validationResults": {"status": "WARNING", "warningMessages": []}}
orig = requests.request
requests.request = lambda *a, **k: R()
c = api_client.ZatcaClient("Simulation", logger=lambda *a: calls.append(a))
code, data = c.report("t", "s", "h", "u", "x")
assert code == 202 and calls[-1][0] == "Reporting" and calls[-1][1] == 202 and c.last_ms is not None
def boom(*a, **k): raise requests.ConnectionError("down")
requests.request = boom
try:
    c.clear("t", "s", "h", "u", "x"); raise AssertionError
except requests.ConnectionError:
    assert calls[-1][0] == "Clearance" and calls[-1][1] == 0 and "down" in calls[-1][4]
requests.request = orig
print("CLIENT OK")

# tax templates
from neotec_saas.saas_fatoora.tax_setup import check_template, split_rows
VAT = {"VAT 15% - DS"}
std = [{"account": "VAT 15% - DS", "charge_type": "On Net Total", "rate": 15}]
assert check_template("Standard (S)", None, std, VAT) == []
assert check_template(None, None, std, set()) == []
lv = lambda r: sorted(l for l, _ in r)
assert lv(check_template("Standard (S)", None, [{"account": "VAT 15% - DS", "charge_type": "On Net Total", "rate": 5}], VAT)) == ["warning"]
assert lv(check_template("Standard (S)", None, [{"account": "VAT 15% - DS", "charge_type": "Actual", "rate": 0}], VAT)) == ["error", "error"]
zero = [{"account": "VAT 15% - DS", "charge_type": "On Net Total", "rate": 0}]
assert check_template("Zero rated (Z)", "VATEX-SA-32", zero, VAT) == []
assert lv(check_template("Zero rated (Z)", None, zero, VAT)) == ["error"]                 # reason missing
assert lv(check_template("Zero rated (Z)", "VATEX-SA-29", zero, VAT)) == ["error"]        # exempt code on zero-rated
assert lv(check_template("Exempt (E)", "VATEX-SA-29", std, VAT)) == ["error"]             # 15% on exempt
assert lv(check_template(None, None, zero, VAT)) == ["warning"]                           # 0% with no reason
assert lv(check_template("Standard (S)", None, [{"account": "Other - DS", "charge_type": "On Net Total", "rate": 15}], VAT)) == ["warning"]  # no VAT row
assert check_template("Zero rated (Z)", "VATEX-SA-35", [{"account": "VAT 15% - DS", "charge_type": None, "rate": 0}], VAT, item_template=True) == []
v, o = split_rows(std + [{"account": "Municipality - DS", "rate": 2}], VAT)
assert len(v) == 1 and len(o) == 1 and split_rows(std, set()) == (std, [])
print("TAX OK")

# invoice-side: VAT rates only from VAT accounts; exemption reason fallbacks
import types as _t
from neotec_saas.saas_fatoora import tax_setup as ts
fr.local = _t.SimpleNamespace()
fr.get_all = lambda dt, filters=None, pluck=None, **k: [types.SimpleNamespace(account="VAT 15% - DS", vat_type="Output"),
    types.SimpleNamespace(account="Input VAT - DS", vat_type="Input")] if dt == "Fatoora VAT Account" else []
CODES = {("Item Tax Template", "Zero Export"): "VATEX-SA-32", ("Sales Taxes and Charges Template", "KSA Exempt"): "VATEX-SA-29"}
fr.get_cached_value = lambda dt, name, field: CODES.get((dt, name))
class Row(dict):
    __getattr__ = dict.get
doc = Row(company="DS", taxes=[Row(charge_type="On Net Total", account_head="VAT 15% - DS", rate=15),
                               Row(charge_type="On Net Total", account_head="Municipality - DS", rate=2),
                               Row(charge_type="Actual", account_head="VAT 15% - DS", rate=0)])
assert ts.vat_base_rates(doc) == {"VAT 15% - DS": 15}
assert ts.exemption_for(Row(fatoora_exemption_code=None, taxes_and_charges="KSA Exempt"), Row(item_tax_template="Zero Export")) == "VATEX-SA-32"
assert ts.exemption_for(Row(fatoora_exemption_code=None, taxes_and_charges="KSA Exempt"), Row()) == "VATEX-SA-29"
assert ts.exemption_for(Row(fatoora_exemption_code="VATEX-SA-35", taxes_and_charges="KSA Exempt"), Row()) == "VATEX-SA-35"
print("INVOICE TAX OK")
