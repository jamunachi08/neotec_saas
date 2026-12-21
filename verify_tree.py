#!/usr/bin/env python3
"""Structural guard for neotec_saas. Run before every commit: python verify_tree.py

Checks: python compiles, DocType folders complete and consistent, hooks paths resolve,
every method called from JS/HTML exists and is whitelisted, Link targets exist,
email templates exist, JSON is valid.
"""

import ast
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(ROOT, "neotec_saas")
errors = []

CORE_DOCTYPES = {
	"Role",
	"Module Def",
	"User", "DocType", "Company", "Item", "Customer", "POS Profile", "Sales Taxes and Charges Template",
	"Mode of Payment", "Role", "Address", "Fiscal Year",
	"Sales Invoice", "Account", "Bank Account", "Branch", "Cost Center",
}


def err(msg):
	errors.append(msg)


# ---------------------------------------------------------------- python
funcs = {}  # module -> {name: is_whitelisted}
for dp, _dn, fns in os.walk(APP):
	for fn in fns:
		path = os.path.join(dp, fn)
		if fn.endswith(".py"):
			src = open(path, encoding="utf-8").read()
			try:
				tree = ast.parse(src)
			except SyntaxError as e:
				err(f"SyntaxError {path}: {e}")
				continue
			mod = os.path.relpath(path, ROOT)[:-3].replace(os.sep, ".")
			if mod.endswith(".__init__"):
				mod = mod[: -len(".__init__")]
			names = {}
			for node in tree.body:
				if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
					wl = any(
						"whitelist" in ast.unparse(d) for d in getattr(node, "decorator_list", [])
					)
					names[node.name] = wl
				elif isinstance(node, ast.Assign):
					for t in node.targets:
						if isinstance(t, ast.Name):
							names[t.id] = False
			funcs[mod] = names
		elif fn.endswith(".json"):
			try:
				json.load(open(path, encoding="utf-8"))
			except Exception as e:
				err(f"Bad JSON {path}: {e}")
		if dp == APP or "__pycache__" in dp:
			continue

# dynamic pqc_* functions in isolation.py
sys.path.insert(0, os.path.join(APP, "saas_tenant"))
from isolation_list import GUARDED_DOCTYPES, PROTECTED_SINGLES, scrub  # noqa: E402

for dt in GUARDED_DOCTYPES:
	funcs.setdefault("neotec_saas.saas_tenant.isolation", {})[f"pqc_{scrub(dt)}"] = False


def resolve(path, need_whitelist=False, where=""):
	mod, _, name = path.rpartition(".")
	if mod not in funcs:
		err(f"{where}: module not found for {path}")
		return
	if name not in funcs[mod]:
		err(f"{where}: {name} not defined in {mod}")
		return
	if need_whitelist and not funcs[mod][name]:
		err(f"{where}: {path} is not @frappe.whitelist")


# ---------------------------------------------------------------- doctypes
defined = set()
modules = [m.strip() for m in open(os.path.join(APP, "modules.txt")) if m.strip()]
for m in modules:
	mdir = os.path.join(APP, m.lower().replace(" ", "_"))
	if not os.path.isfile(os.path.join(mdir, "__init__.py")):
		err(f"module folder missing __init__: {mdir}")
	ddir = os.path.join(mdir, "doctype")
	if not os.path.isdir(ddir):
		continue
	for dt in sorted(os.listdir(ddir)):
		p = os.path.join(ddir, dt)
		if not os.path.isdir(p) or dt.startswith("__"):
			continue
		for need in ("__init__.py", f"{dt}.json", f"{dt}.py"):
			if not os.path.exists(os.path.join(p, need)):
				err(f"{dt}: missing {need}")
		meta = json.load(open(os.path.join(p, f"{dt}.json")))
		defined.add(meta["name"])
		if meta["name"].lower().replace(" ", "_") != dt:
			err(f"{dt}: name {meta['name']} does not match folder")
		if meta["module"] != m:
			err(f"{dt}: module {meta['module']} != {m}")
		ctrl = open(os.path.join(p, f"{dt}.py")).read()
		cls = meta["name"].replace(" ", "")
		if f"class {cls}(" not in ctrl:
			err(f"{dt}: controller class {cls} missing")
		fns = [f["fieldname"] for f in meta["fields"]]
		if fns != meta["field_order"]:
			err(f"{dt}: field_order mismatch")
		if len(fns) != len(set(fns)):
			err(f"{dt}: duplicate fieldnames")
		if meta.get("title_field") and meta["title_field"] not in fns:
			err(f"{dt}: title_field missing")
		if meta.get("autoname", "").startswith("field:") and meta["autoname"][6:] not in fns:
			err(f"{dt}: autoname field missing")

for dp, _dn, fns in os.walk(APP):
	for fn in fns:
		if fn.endswith(".json") and "/doctype/" in dp.replace(os.sep, "/"):
			meta = json.load(open(os.path.join(dp, fn)))
			for f in meta.get("fields", []):
				if f["fieldtype"] in ("Link", "Table") and f.get("options") not in defined | CORE_DOCTYPES:
					err(f"{meta['name']}.{f['fieldname']}: unknown target {f.get('options')}")

# ---------------------------------------------------------------- hooks
hooks_src = open(os.path.join(APP, "hooks.py")).read()
for path in set(re.findall(r'"(neotec_saas\.[a-z_.]+)"', hooks_src)):
	if path.startswith("neotec_saas.saas_tenant.isolation.pqc_"):
		continue
	resolve(path, where="hooks.py")
for dt in GUARDED_DOCTYPES:
	resolve(f"neotec_saas.saas_tenant.isolation.pqc_{scrub(dt)}", where="hooks pqc")

# scheduler / enqueue strings in python
for dp, _dn, fns in os.walk(APP):
	for fn in fns:
		if fn.endswith(".py") and fn != "hooks.py":
			src = open(os.path.join(dp, fn)).read()
			for path in re.findall(r'"(neotec_saas\.[a-z_]+(?:\.[a-z_]+)+)"', src):
				if path.count(".") >= 2 and not path.endswith(".html"):
					resolve(path, where=f"{fn} string")

# ---------------------------------------------------------------- JS / HTML method calls
call_re = re.compile(r'["\'](neotec_saas\.[a-z_]+(?:\.[a-z_]+)+)["\']')
for dp, _dn, fns in os.walk(APP):
	for fn in fns:
		if fn.endswith((".js", ".html")):
			src = open(os.path.join(dp, fn), encoding="utf-8").read()
			for path in call_re.findall(src):
				resolve(path, need_whitelist=True, where=fn)
			for path in re.findall(r"/api/method/(neotec_saas\.[a-z_.]+)", src):
				resolve(path, need_whitelist=True, where=fn)

# api/method URLs built in python must be whitelisted
for dp, _dn, fns in os.walk(APP):
	for fn in fns:
		if fn.endswith(".py"):
			for path in re.findall(r"/api/method/(neotec_saas\.[a-z_.]+)", open(os.path.join(dp, fn)).read()):
				if not path.endswith("."):  # prefixes like ...saas_tenant.api. are allow-lists
					resolve(path, need_whitelist=True, where=fn)

# ---------------------------------------------------------------- templates
for dp, _dn, fns in os.walk(APP):
	for fn in fns:
		if fn.endswith(".py"):
			for t in re.findall(r'template=f?"(nsaas_[a-z_{}]+)"', open(os.path.join(dp, fn)).read()):
				if "{" in t:
					continue
				if not os.path.exists(os.path.join(APP, "templates", "emails", t + ".html")):
					err(f"{fn}: email template {t} missing")
for t in ("otp", "welcome", "payment_received", "invoice_due", "trial_ending", "suspended"):
	if not os.path.exists(os.path.join(APP, "templates", "emails", f"nsaas_{t}.html")):
		err(f"email template nsaas_{t} missing")
for page in ("saas", "signup", "cloud", "cloudpay"):
	for ext in (".html", ".py"):
		if not os.path.exists(os.path.join(APP, "www", page + ext)):
			err(f"www/{page}{ext} missing")

# ---------------------------------------------------------------- translations
import csv as _csv, subprocess as _sp
_r = _sp.run([sys.executable, os.path.join(ROOT, "dev", "build_translations.py")], capture_output=True, text=True)
if _r.returncode != 0:
	err("translations: " + (_r.stdout + _r.stderr).strip()[:800])
else:
	_rows = list(_csv.reader(open(os.path.join(APP, "translations", "ar.csv"), encoding="utf-8")))
	if len(_rows) < 500:
		err(f"translations/ar.csv has only {len(_rows)} rows")
	if not os.path.exists(os.path.join(APP, "locale", "ar.po")):
		err("locale/ar.po missing")

if errors:
	print("verify_tree FAILED:")
	for e in errors:
		print("  -", e)
	sys.exit(1)
print(f"verify_tree OK - {len(defined)} doctypes, {sum(len(v) for v in funcs.values())} symbols checked")
