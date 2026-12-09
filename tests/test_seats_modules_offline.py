"""Offline checks for v1.2 users / modules / access logic (no bench needed)."""
import datetime, sys, types

fr = types.ModuleType("frappe")
fr._ = lambda s, *a, **k: s
fr.whitelist = lambda *a, **k: (lambda f: f)
class _D(dict):
    __getattr__ = dict.get
    def __setattr__(self, k, v): self[k] = v
fr._dict = _D
class Thrown(Exception): pass
def throw(msg, *a, **k): raise Thrown(msg)
fr.throw = throw
fr.PermissionError = type("PE", (Exception,), {})
fr.local = types.SimpleNamespace()
u = types.ModuleType("frappe.utils")
def getdate(x=None):
    if isinstance(x, datetime.date): return x
    return datetime.date.fromisoformat(str(x)) if x else datetime.date(2026, 12, 9)
u.getdate = getdate
u.nowdate = lambda: "2026-12-09"
u.add_days = lambda d, n: getdate(d) + datetime.timedelta(days=int(n))
u.cint = lambda x: int(float(x or 0))
u.flt = lambda x, p=None: round(float(x or 0), p) if p is not None else float(x or 0)
fr.utils = u
sys.modules.update({"frappe": fr, "frappe.utils": u})
sys.path.insert(0, __file__.rsplit("/tests/", 1)[0])

from neotec_saas.saas_hub.catalog import closure, prorate, select_modules
from neotec_saas.saas_tenant.team import allowed_restrictions, count_seats, sod_conflicts

cat = {
    "accounting": {"title": "Accounting", "is_core": 1, "depends_on": []},
    "sales": {"title": "Sales", "depends_on": ["accounting"]},
    "inventory": {"title": "Inventory", "depends_on": ["accounting"]},
    "pos": {"title": "POS", "depends_on": ["sales", "inventory"]},
    "manufacturing": {"title": "Manufacturing", "depends_on": ["inventory", "purchasing"]},
    "purchasing": {"title": "Purchasing", "depends_on": ["accounting"]},
    "hr": {"title": "HR", "depends_on": ["accounting"]},
}

# dependency closure keeps catalog order and pulls in everything needed
assert closure(["pos"], cat) == ["accounting", "sales", "inventory", "pos"], closure(["pos"], cat)
assert closure(["manufacturing", "nope"], cat) == ["accounting", "inventory", "manufacturing", "purchasing"]

# proration: 30-day period, 10 days left including today
amt, left = prorate(300, "2026-11-30", "2026-12-29", "2026-12-20")
assert (amt, left) == (100.0, 10), (amt, left)
assert prorate(300, "2026-11-30", "2026-12-29", "2027-01-05") == (0.0, 0)

starter = {"included": {"accounting", "sales", "inventory", "pos", "purchasing"}, "offered": set(cat) - {"hr"},
           "allow_addon": True, "max_pick": 0, "choice": True}
sel = select_modules(["pos", "manufacturing"], cat, starter)
src = {x["key"]: x["source"] for x in sel}
assert src == {"accounting": "Included", "sales": "Included", "inventory": "Included", "pos": "Included",
               "manufacturing": "Add-on", "purchasing": "Included"}, src
# HR needs an app the plan does not have
try:
    select_modules(["hr"], cat, starter); raise AssertionError("hr allowed")
except Thrown as e:
    print("blocked:", e)
# no add-ons sold on this plan
try:
    select_modules(["manufacturing"], cat, dict(starter, allow_addon=False, offered=starter["included"])); raise AssertionError
except Thrown as e:
    print("blocked:", e)
# pick-2 plan
pick2 = dict(starter, max_pick=2)
assert len(select_modules(["sales", "inventory"], cat, pick2)) == 3
try:
    select_modules(["pos"], cat, pick2); raise AssertionError("3 picks allowed")
except Thrown as e:
    print("blocked:", e)
# plan without customer choice: everything included, core always present
fixed = select_modules([], cat, dict(starter, choice=False))
assert {x["key"] for x in fixed} == starter["included"]

# seats: 4 users, 2 qualify as view-only, plan gives 1 free viewer -> 3 paid seats
c = count_seats(["a", "b", "c", "d"], {"c", "d"}, 1)
assert c == {"full": 3, "viewers": 2, "viewers_free_used": 1}, c
assert count_seats(["a", "b"], set(), 5)["full"] == 2

# segregation of duties + restriction types
assert sod_conflicts(["cashier", "accountant", "sales_rep"], {"cashier": ["accountant"]}) == [("accountant", "cashier")]
assert sod_conflicts(["cashier"], {"cashier": ["accountant"]}) == []
assert allowed_restrictions([{"restrict_company": 1, "restrict_pos_profile": 1}, {"restrict_warehouse": 1}]) == {"Company", "POS Profile", "Warehouse"}
print("ALL OK")
