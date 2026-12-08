"""Generate DocType JSON + package scaffolding from dev/doctype_specs.py.

Usage: python dev/gen_doctypes.py
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
APP = os.path.join(ROOT, "neotec_saas")
sys.path.insert(0, HERE)

from doctype_specs import SPECS  # noqa: E402

TS = "2026-12-09 00:00:00.000000"


def scrub(s):
	return s.lower().replace(" ", "_").replace("-", "_")


def build(spec):
	fields, order, counters = [], [], {}
	for f in spec["fields"]:
		f = dict(f)
		if f["fieldname"].startswith("__"):
			kind = {"Section Break": "section", "Column Break": "column", "Tab Break": "tab"}[f["fieldtype"]]
			counters[kind] = counters.get(kind, 0) + 1
			base = f["fieldname"].strip("_")
			f["fieldname"] = f"{base}_{kind}" if base not in ("sb", "cb") else f"{kind}_break_{counters[kind]}"
		fields.append(f)
		order.append(f["fieldname"])
	names = [f["fieldname"] for f in fields]
	assert len(names) == len(set(names)), f"duplicate fieldnames in {spec['name']}"

	perms = list(spec.get("permissions", []))
	perms += spec.get("extra_perms", [])
	doc = {
		"actions": [],
		"creation": TS,
		"doctype": "DocType",
		"engine": "InnoDB",
		"field_order": order,
		"fields": fields,
		"index_web_pages_for_search": 0,
		"links": [],
		"modified": TS,
		"modified_by": "Administrator",
		"module": spec["module"],
		"name": spec["name"],
		"owner": "Administrator",
		"permissions": perms,
		"sort_field": "creation",
		"sort_order": "DESC",
		"states": [],
	}
	for key in ("issingle", "istable", "is_submittable", "track_changes"):
		if spec.get(key):
			doc[key] = 1
	if spec.get("autoname"):
		doc["autoname"] = spec["autoname"]
		an = spec["autoname"]
		doc["naming_rule"] = (
			"By fieldname" if an.startswith("field:") else "Expression" if an.startswith("format:") else "Random" if an == "hash" else "Expression (old style)"
		)
	for key in ("title_field", "search_fields"):
		if spec.get(key):
			doc[key] = spec[key]
	if spec.get("istable"):
		doc["editable_grid"] = 1
		doc["permissions"] = []
	return doc


def ensure_init(path):
	os.makedirs(path, exist_ok=True)
	init = os.path.join(path, "__init__.py")
	if not os.path.exists(init):
		open(init, "w").close()


def main():
	for spec in SPECS:
		mod_dir = os.path.join(APP, scrub(spec["module"]))
		ensure_init(mod_dir)
		ensure_init(os.path.join(mod_dir, "doctype"))
		dt_dir = os.path.join(mod_dir, "doctype", scrub(spec["name"]))
		ensure_init(dt_dir)
		with open(os.path.join(dt_dir, scrub(spec["name"]) + ".json"), "w", encoding="utf-8") as fh:
			json.dump(build(spec), fh, indent=1, ensure_ascii=False, sort_keys=True)
			fh.write("\n")
		ctrl = os.path.join(dt_dir, scrub(spec["name"]) + ".py")
		if not os.path.exists(ctrl):
			cls = spec["name"].replace(" ", "")
			with open(ctrl, "w") as fh:
				fh.write(f"from frappe.model.document import Document\n\n\nclass {cls}(Document):\n\tpass\n")
	print(f"Generated {len(SPECS)} doctypes")


if __name__ == "__main__":
	main()
