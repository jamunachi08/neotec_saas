"""Ready-made KSA VAT setup per company: VAT accounts, Sales and Purchase Taxes and Charges
Templates, Item Tax Templates and an export tax rule, each carrying its ZATCA tax category and
exemption reason.

plan() is pure (offline-tested). setup() applies it on a site and is safe to run again: existing
templates are kept, and only get their ZATCA fields filled when asked.
"""

import frappe
from frappe import _
from frappe.utils import cint

from .zatca.constants import VATEX

S, Z, E, O = "Standard (S)", "Zero rated (Z)", "Exempt (E)", "Out of scope (O)"
OUTPUT_NAME, INPUT_NAME = "Output VAT 15%", "Input VAT 15%"
EXPORT_TAX_CATEGORY = "KSA Export"

# title, category, exemption code, rate, VAT included in price, default, tax category
SALES = [
	("KSA VAT 15%", S, None, 15, 0, 1, None),
	("KSA VAT 15% Inclusive", S, None, 15, 1, 0, None),
	("KSA Zero Rated - Export of Goods", Z, "VATEX-SA-32", 0, 0, 0, EXPORT_TAX_CATEGORY),
	("KSA Zero Rated - Export of Services", Z, "VATEX-SA-33", 0, 0, 0, None),
	("KSA Zero Rated - International Transport of Goods", Z, "VATEX-SA-34-1", 0, 0, 0, None),
	("KSA Zero Rated - International Passenger Transport", Z, "VATEX-SA-34-2", 0, 0, 0, None),
	("KSA Zero Rated - Medicines and Medical Equipment", Z, "VATEX-SA-35", 0, 0, 0, None),
	("KSA Zero Rated - Qualifying Metals", Z, "VATEX-SA-36", 0, 0, 0, None),
	("KSA Zero Rated - Private Education to Citizens", Z, "VATEX-SA-EDU", 0, 0, 0, None),
	("KSA Zero Rated - Private Healthcare to Citizens", Z, "VATEX-SA-HEA", 0, 0, 0, None),
	("KSA Zero Rated - Qualified Military Goods", Z, "VATEX-SA-MLTRY", 0, 0, 0, None),
	("KSA Exempt - Financial Services", E, "VATEX-SA-29", 0, 0, 0, None),
	("KSA Exempt - Life Insurance", E, "VATEX-SA-29-7", 0, 0, 0, None),
	("KSA Exempt - Residential Real Estate", E, "VATEX-SA-30", 0, 0, 0, None),
	("KSA Out of Scope", O, "VATEX-SA-OOS", 0, 0, 0, None),
]

# title, category, rate, included, default, reverse charge
PURCHASE = [
	("KSA Input VAT 15%", S, 15, 0, 1, 0),
	("KSA Input VAT 15% Inclusive", S, 15, 1, 0, 0),
	("KSA Reverse Charge 15% - Imported Services", S, 15, 0, 0, 1),
	("KSA Purchase Zero Rated", Z, 0, 0, 0, 0),
	("KSA Purchase Exempt", E, 0, 0, 0, 0),
	("KSA Purchase Out of Scope", O, 0, 0, 0, 0),
]

# Item-level rates: goods or services that are always taxed this way, whoever buys them.
# title, category, exemption code, rate
ITEM = [
	("KSA VAT 15%", S, None, 15),
	("KSA Zero Rated - Medicines and Medical Equipment", Z, "VATEX-SA-35", 0),
	("KSA Zero Rated - Qualifying Metals", Z, "VATEX-SA-36", 0),
	("KSA Zero Rated - Qualified Military Goods", Z, "VATEX-SA-MLTRY", 0),
	("KSA Zero Rated - Qualifying Means of Transport", Z, "VATEX-SA-34-4", 0),
	("KSA Exempt - Financial Services", E, "VATEX-SA-29", 0),
	("KSA Exempt - Life Insurance", E, "VATEX-SA-29-7", 0),
	("KSA Exempt - Residential Real Estate", E, "VATEX-SA-30", 0),
	("KSA Out of Scope", O, "VATEX-SA-OOS", 0),
]


# ------------------------------------------------------------------ pure plan
def plan(abbr: str, output_account: str, input_account: str, sales=1, purchase=1, item=1, cost_center=None) -> list:
	"""Documents to create: [{doctype, name, values}] where values is a dict ready for frappe.get_doc."""
	docs = []
	if sales:
		for title, cat, code, rate, incl, default, tax_cat in SALES:
			row = {"charge_type": "On Net Total", "account_head": output_account, "rate": rate,
				"description": _("VAT {0}%").format(rate) if rate else title, "included_in_print_rate": incl}
			if cost_center:
				row["cost_center"] = cost_center
			docs.append({"doctype": "Sales Taxes and Charges Template", "name": f"{title} - {abbr}", "default": default,
				"values": {"title": title, "fatoora_tax_category": cat, "fatoora_exemption_code": code,
					"tax_category": tax_cat, "taxes": [row]}})
	if purchase:
		for title, cat, rate, incl, default, reverse in PURCHASE:
			rows = [{"category": "Total", "add_deduct_tax": "Add", "charge_type": "On Net Total", "account_head": input_account,
				"rate": rate, "description": _("Input VAT {0}%").format(rate) if rate else title, "included_in_print_rate": incl}]
			if reverse:
				# self-assessed: input VAT claimed and the same output VAT owed, net zero to the supplier
				rows.append({"category": "Total", "add_deduct_tax": "Deduct", "charge_type": "On Net Total",
					"account_head": output_account, "rate": rate, "description": _("Output VAT {0}% (reverse charge)").format(rate)})
			if cost_center:
				for r in rows:
					r["cost_center"] = cost_center
			docs.append({"doctype": "Purchase Taxes and Charges Template", "name": f"{title} - {abbr}", "default": default,
				"values": {"title": title, "fatoora_tax_category": cat, "taxes": rows}})
	if item:
		for title, cat, code, rate in ITEM:
			docs.append({"doctype": "Item Tax Template", "name": f"{title} - {abbr}", "default": 0,
				"values": {"title": title, "fatoora_tax_category": cat, "fatoora_exemption_code": code,
					"taxes": [{"tax_type": output_account, "tax_rate": rate}, {"tax_type": input_account, "tax_rate": rate}]}})
	return docs


def plan_errors(docs: list) -> list:
	"""Self-check of a plan: codes exist and belong to their category (pure)."""
	from .tax_setup import letter

	out = []
	for d in docs:
		v = d["values"]
		code, cat = v.get("fatoora_exemption_code"), letter(v.get("fatoora_tax_category"))
		if code and (code not in VATEX or VATEX[code][0] != cat):
			out.append(f"{d['name']}: {code} does not belong to {cat}")
		if cat != "S" and any((r.get("rate") or r.get("tax_rate")) for r in v["taxes"]):
			out.append(f"{d['name']}: category {cat} with a VAT rate")
	return out


# ------------------------------------------------------------------ site
def _tax_parent(company: str) -> str | None:
	"""The 'Duties and Taxes' group (or another tax group) under liabilities."""
	for filters in (
		{"company": company, "is_group": 1, "account_type": "Tax"},
		{"company": company, "is_group": 1, "account_name": ["like", "%Duties and Taxes%"]},
		{"company": company, "is_group": 1, "root_type": "Liability", "account_name": ["like", "%Current Liabilities%"]},
	):
		name = frappe.db.get_value("Account", filters, "name", order_by="lft")
		if name:
			return name
	return None


def find_vat_accounts(company: str) -> dict:
	"""Best guess of the company's output and input VAT accounts (may be None)."""
	out = {"output": None, "input": None}
	listed = frappe.get_all("Fatoora VAT Account", filters={"parent": "Fatoora Settings", "company": company}, fields=["account", "vat_type"])
	outs = [r.account for r in listed if (r.vat_type or "Output") == "Output"]
	ins = [r.account for r in listed if r.vat_type == "Input"]
	if len(outs) == 1:
		out["output"] = outs[0]
	if len(ins) == 1:
		out["input"] = ins[0]
	leaves = frappe.get_all("Account", filters={"company": company, "is_group": 0, "account_type": "Tax", "disabled": 0},
		fields=["name", "account_name"])
	for a in leaves:
		n = (a.account_name or "").lower()
		if "vat" not in n and "ضريبة" not in n:
			continue
		if not out["output"] and ("output" in n or "payable" in n or "مخرجات" in n):
			out["output"] = a.name
		if not out["input"] and ("input" in n or "receivable" in n or "recoverable" in n or "مدخلات" in n):
			out["input"] = a.name
	return out


def _ensure_account(company: str, account_name: str) -> tuple:
	abbr = frappe.get_cached_value("Company", company, "abbr")
	name = f"{account_name} - {abbr}"
	if frappe.db.exists("Account", name):
		return name, False
	parent = _tax_parent(company)
	if not parent:
		frappe.throw(_("No 'Duties and Taxes' account group found for {0}. Choose the VAT accounts instead.").format(company))
	acc = frappe.get_doc({"doctype": "Account", "account_name": account_name, "company": company, "parent_account": parent,
		"account_type": "Tax", "tax_rate": 15, "is_group": 0})
	acc.flags.ignore_permissions = True
	acc.insert()
	return acc.name, True


def _ensure_tax_category(name: str):
	if frappe.db.exists("DocType", "Tax Category") and not frappe.db.exists("Tax Category", name):
		frappe.get_doc({"doctype": "Tax Category", "title": name}).insert(ignore_permissions=True)


def _set_fields(doctype, name, values) -> bool:
	meta = frappe.get_meta(doctype)
	upd = {k: values.get(k) for k in ("fatoora_tax_category", "fatoora_exemption_code") if meta.has_field(k) and values.get(k)}
	current = frappe.db.get_value(doctype, name, list(upd), as_dict=True) if upd else {}
	upd = {k: v for k, v in upd.items() if not (current or {}).get(k)}
	if upd:
		frappe.db.set_value(doctype, name, upd)
	return bool(upd)


@frappe.whitelist()
def suggest(company: str) -> dict:
	frappe.only_for(("System Manager", "Fatoora Manager", "Accounts Manager"))
	return find_vat_accounts(company)


@frappe.whitelist()
def setup(company: str, output_account: str | None = None, input_account: str | None = None, sales: int = 1, purchase: int = 1,
		item: int = 1, export_rule: int = 1, fill_existing: int = 1) -> dict:
	"""Create the KSA tax setup for a company. Returns what was created, kept and updated."""
	frappe.only_for(("System Manager", "Fatoora Manager", "Accounts Manager"))
	if not frappe.db.exists("Company", company):
		frappe.throw(_("Company {0} not found").format(company))
	co = frappe.get_cached_doc("Company", company)
	report = {"accounts": [], "created": [], "kept": [], "updated": [], "rules": [], "notes": []}

	found = find_vat_accounts(company)
	for key, given, default_name in (("output", output_account, OUTPUT_NAME), ("input", input_account, INPUT_NAME)):
		acc = given or found[key]
		if acc:
			if frappe.db.get_value("Account", acc, "company") != company:
				frappe.throw(_("Account {0} does not belong to {1}").format(acc, company))
			report["accounts"].append({"account": acc, "role": key, "created": 0})
		else:
			acc, made = _ensure_account(company, default_name)
			report["accounts"].append({"account": acc, "role": key, "created": int(made)})
		if key == "output":
			output_account = acc
		else:
			input_account = acc
	if output_account == input_account:
		frappe.throw(_("Output and input VAT need separate accounts so the VAT return can tell them apart"))

	# output VAT is what ZATCA sees as VAT on sales
	s = frappe.get_single("Fatoora Settings")
	changed = False
	for acc, kind in ((output_account, "Output"), (input_account, "Input")):
		if not any(r.company == company and r.account == acc for r in s.vat_accounts):
			s.append("vat_accounts", {"company": company, "account": acc, "vat_type": kind})
			report["notes"].append(_("{0} added to the VAT accounts in Fatoora Settings").format(acc))
			changed = True
	if changed:
		s.flags.ignore_permissions = True
		s.save()
		frappe.local.fatoora_vat_cache = {}

	if cint(sales):
		_ensure_tax_category(EXPORT_TAX_CATEGORY)
	docs = plan(co.abbr, output_account, input_account, cint(sales), cint(purchase), cint(item), co.cost_center)
	for d in docs:
		dt = d["doctype"]
		if not frappe.db.exists("DocType", dt):
			continue
		meta = frappe.get_meta(dt)
		if frappe.db.exists(dt, d["name"]):
			if cint(fill_existing) and _set_fields(dt, d["name"], d["values"]):
				report["updated"].append({"doctype": dt, "name": d["name"]})
			else:
				report["kept"].append({"doctype": dt, "name": d["name"]})
			continue
		values = {k: v for k, v in d["values"].items() if k in ("title", "taxes") or meta.has_field(k)}
		if not values.get("tax_category"):
			values.pop("tax_category", None)
		values.update(doctype=dt, company=company)
		if d["default"] and meta.has_field("is_default") and not frappe.db.exists(dt, {"company": company, "is_default": 1}):
			values["is_default"] = 1
		doc = frappe.get_doc(values)
		doc.flags.ignore_permissions = True
		doc.insert()
		report["created"].append({"doctype": dt, "name": doc.name})

	if cint(sales) and cint(export_rule) and frappe.db.exists("DocType", "Tax Rule"):
		tpl = f"KSA Zero Rated - Export of Goods - {co.abbr}"
		if frappe.db.exists("Sales Taxes and Charges Template", tpl):
			if frappe.db.exists("Tax Rule", {"company": company, "tax_type": "Sales", "tax_category": EXPORT_TAX_CATEGORY}):
				report["rules"].append({"name": tpl, "created": 0})
			else:
				rule = frappe.get_doc({"doctype": "Tax Rule", "tax_type": "Sales", "company": company, "tax_category": EXPORT_TAX_CATEGORY,
					"sales_tax_template": tpl, "priority": 1})
				rule.flags.ignore_permissions = True
				rule.insert()
				report["rules"].append({"name": rule.name, "created": 1})
				report["notes"].append(_("Customers with Tax Category '{0}' now get the export template automatically").format(EXPORT_TAX_CATEGORY))
	return report
