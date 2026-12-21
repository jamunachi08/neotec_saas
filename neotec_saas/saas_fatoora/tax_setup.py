"""Link between ERPNext tax templates and ZATCA.

- Sales Taxes and Charges Template / Item Tax Template carry a ZATCA tax category (S, Z, E, O)
  and, for 0% VAT, the exemption reason (VATEX code). Invoices pick the code up automatically.
- Fatoora Settings lists the VAT accounts per company. Only those rows count as VAT in the
  ZATCA XML; with none listed, every "On Net Total" row counts (v1.0 behaviour).
- Templates and invoices are checked so a wrong setup is caught before ZATCA rejects it.

check_template / split_rows are pure (offline-tested).
"""

import frappe
from frappe import _
from frappe.utils import cint, flt

from .zatca.constants import VATEX

CATEGORIES = {"Standard (S)": "S", "Zero rated (Z)": "Z", "Exempt (E)": "E", "Out of scope (O)": "O"}
CATEGORY_OPTIONS = "\n" + "\n".join(CATEGORIES)
STANDARD_RATE = 15.0
SUPPORTED_CHARGE = "On Net Total"


# ------------------------------------------------------------------ pure helpers
def letter(category: str | None) -> str:
	return CATEGORIES.get(category or "", "")


def split_rows(rows: list, vat_accounts: set) -> tuple:
	"""-> (vat_rows, other_rows). With no VAT accounts configured, every row is VAT."""
	if not vat_accounts:
		return list(rows), []
	vat = [r for r in rows if r.get("account") in vat_accounts]
	return vat, [r for r in rows if r.get("account") not in vat_accounts]


def check_template(category: str | None, code: str | None, rows: list, vat_accounts: set, item_template=False, charges: set | None = None) -> list:
	"""rows: [{account, charge_type, rate}] (item templates: charge_type None).
	Returns [(level, message)] with level 'error' (ZATCA would get wrong data) or 'warning'."""
	out = []
	cat, code = letter(category), (code or "").strip()
	charges = charges or set()
	ordered = list(rows)
	rows = [r for r in rows if r.get("account") not in charges]
	vat, _other = split_rows(rows, vat_accounts)
	if vat_accounts and not vat:
		out.append(("warning", _("No VAT account row. Add a row for one of the VAT accounts in Fatoora Settings.")))
	ok_types = (SUPPORTED_CHARGE, "On Previous Row Total")
	for r in vat:
		ct = r.get("charge_type") or SUPPORTED_CHARGE
		if item_template or ct == SUPPORTED_CHARGE:
			continue
		pos = ordered.index(r)
		if ct == "On Previous Row Total" and pos > 0 and all(b.get("account") in charges for b in ordered[:pos]):
			continue
		out.append(("error", _("VAT row {0} uses charge type '{1}'. ZATCA needs 'On Net Total'.").format(r.get("account"), r.get("charge_type"))))
	rate = flt(sum(flt(r.get("rate")) for r in vat if item_template or (r.get("charge_type") or SUPPORTED_CHARGE) in ok_types), 2)
	if code and code not in VATEX:
		out.append(("error", _("{0} is not a ZATCA exemption reason").format(code)))
	if cat == "S":
		if vat and rate <= 0:
			out.append(("error", _("Category is Standard but the VAT rate is 0%")))
		elif vat and rate != STANDARD_RATE:
			out.append(("warning", _("VAT rate is {0}%. The KSA standard rate is 15%.").format(rate)))
		if code:
			out.append(("error", _("Standard-rated templates must not have an exemption reason")))
	elif cat in ("Z", "E", "O"):
		if rate > 0:
			out.append(("error", _("Category is {0} but the VAT rate is {1}%").format(category, rate)))
		if not code:
			out.append(("error", _("Choose the ZATCA exemption reason for {0}").format(category)))
		elif code in VATEX and VATEX[code][0] != cat:
			out.append(("error", _("Exemption reason {0} belongs to category {1}, not {2}").format(code, VATEX[code][0], cat)))
	else:
		if vat and rate == 0 and not code:
			out.append(("warning", _("0% VAT without a ZATCA exemption reason: invoices will ask for one")))
		if not vat and not item_template and not code:
			out.append(("warning", _("No VAT row and no ZATCA category")))
	return out


# ------------------------------------------------------------------ site data
def vat_accounts(company: str | None) -> set:
	if not company:
		return set()
	key = f"fatoora_vat_accounts:{company}"
	cached = getattr(frappe.local, "fatoora_vat_cache", None)
	if cached is None:
		cached = frappe.local.fatoora_vat_cache = {}
	if key not in cached:
		rows = frappe.get_all("Fatoora VAT Account", filters={"parent": "Fatoora Settings", "company": company}, fields=["account", "vat_type"])
		cached[key] = {r.account for r in rows if (r.vat_type or "Output") == "Output"}
		cached["in:" + key] = {r.account for r in rows if r.vat_type == "Input"}
	return cached[key]


def input_vat_accounts(company: str | None) -> set:
	"""Input VAT accounts of a company (Fatoora Settings, type Input)."""
	if not company:
		return set()
	vat_accounts(company)
	return frappe.local.fatoora_vat_cache.get(f"in:fatoora_vat_accounts:{company}", set())


def _company_uses_zatca(company) -> bool:
	return bool(company and frappe.db.exists("Fatoora Device", {"company": company}))


def template_rows(doctype: str, name: str) -> list:
	if doctype == "Item Tax Template":
		return [{"account": r.tax_type, "charge_type": None, "rate": r.tax_rate}
			for r in frappe.get_all("Item Tax Template Detail", filters={"parent": name}, fields=["tax_type", "tax_rate"])]
	return [{"account": r.account_head, "charge_type": r.charge_type, "rate": r.rate}
		for r in frappe.get_all("Sales Taxes and Charges", filters={"parent": name, "parenttype": doctype}, fields=["account_head", "charge_type", "rate"], order_by="idx asc")]


def exemption_for(doc, item) -> str:
	"""0%-VAT reason for a line: its Item Tax Template, else the invoice, else the invoice's tax template."""
	tpl = item.get("item_tax_template")
	if tpl:
		code = frappe.get_cached_value("Item Tax Template", tpl, "fatoora_exemption_code")
		if code:
			return code
	if doc.get("fatoora_exemption_code"):
		return doc.fatoora_exemption_code
	if doc.get("taxes_and_charges"):
		tdt = "Purchase Taxes and Charges Template" if doc.doctype == "Purchase Invoice" else "Sales Taxes and Charges Template"
		return frappe.get_cached_value(tdt, doc.taxes_and_charges, "fatoora_exemption_code") or ""
	return ""


def charge_account_set(company) -> set:
	from .monitor import settings

	return {r.account for r in settings().get("charge_accounts") or [] if r.company == company}


def is_vat_row(t, accs: set, charges: set) -> bool:
	return t.account_head not in charges and (not accs or t.account_head in accs)


def vat_base_rates(doc) -> dict:
	"""VAT rate per account from the invoice's tax table: VAT accounts only, charge accounts excluded,
	'On Net Total' or 'On Previous Row Total' (VAT on lines plus charges)."""
	accs, charges = vat_accounts(doc.company), charge_account_set(doc.company)
	base = {}
	for t in doc.get("taxes") or []:
		if t.charge_type in (SUPPORTED_CHARGE, "On Previous Row Total") and is_vat_row(t, accs, charges):
			base[t.account_head] = base.get(t.account_head, 0) + flt(t.rate)
	return base


def check_vat_rows(rows: list, accs: set, charges: dict) -> list:
	"""rows: [{idx, account, charge_type, amount}] in order; charges: {account: category letter}.
	VAT rows must be 'On Net Total', or 'On Previous Row Total' when every row before is a
	standard-rated charge. Returns error messages (pure)."""
	out = []
	for i, r in enumerate(rows):
		if r["account"] in charges or (accs and r["account"] not in accs) or not flt(r.get("amount")):
			continue
		ct = r.get("charge_type")
		if ct == SUPPORTED_CHARGE:
			continue
		before = rows[:i]
		if ct == "On Previous Row Total" and before and all(b["account"] in charges and charges[b["account"]] == "S" for b in before):
			continue
		out.append(_("Tax row {0} ({1}) uses charge type '{2}'. ZATCA needs VAT as 'On Net Total', or 'On Previous Row Total' directly after standard-rated charge rows.").format(
			r["idx"], r["account"], ct))
	return out


# ------------------------------------------------------------------ hooks
def validate_template(doc, method=None):
	"""Sales Taxes and Charges Template / Item Tax Template validate."""
	if doc.get("fatoora_tax_category") and letter(doc.fatoora_tax_category) == "S":
		doc.fatoora_exemption_code = None
	if not doc.get("fatoora_tax_category") and not doc.get("fatoora_exemption_code") and not _company_uses_zatca(doc.company):
		return
	item = doc.doctype == "Item Tax Template"
	rows = (
		[{"account": r.tax_type, "charge_type": None, "rate": r.tax_rate} for r in doc.get("taxes") or []]
		if item else [{"account": r.account_head, "charge_type": r.charge_type, "rate": r.rate} for r in doc.get("taxes") or []]
	)
	issues = check_template(doc.get("fatoora_tax_category"), doc.get("fatoora_exemption_code"), rows, vat_accounts(doc.company), item, charge_account_set(doc.company))
	errors = [m for lvl, m in issues if lvl == "error"]
	if errors:
		frappe.throw("<br>".join(errors), title=_("ZATCA tax setup"))
	for _lvl, m in issues:
		frappe.msgprint(m, title=_("ZATCA tax setup"), indicator="orange")


def validate_invoice(doc, method=None):
	"""Sales / POS Invoice validate: fill the exemption reason from the template; on submit,
	stop tax rows ZATCA cannot represent."""
	if not _company_uses_zatca(doc.company):
		return
	if not doc.get("fatoora_exemption_code") and doc.get("taxes_and_charges"):
		code = frappe.get_cached_value("Sales Taxes and Charges Template", doc.taxes_and_charges, "fatoora_exemption_code")
		if code:
			doc.fatoora_exemption_code = code
	if cint(doc.docstatus) != 1:
		return
	from .monitor import settings

	accs = vat_accounts(doc.company)
	charges = {r.account: letter(r.vat_category) or "S" for r in settings().get("charge_accounts") or [] if r.company == doc.company}
	errors = check_vat_rows(
		[{"idx": t.idx, "account": t.account_head, "charge_type": t.charge_type, "amount": t.tax_amount} for t in doc.get("taxes") or []],
		accs, charges)
	if errors:
		frappe.throw("<br>".join(errors), title=_("ZATCA"))
	for t in doc.get("taxes") or []:
		is_vat = is_vat_row(t, accs, set(charges))
		if accs and not is_vat and t.account_head not in charges and flt(t.tax_amount):
			frappe.msgprint(
				_("Tax row {0} ({1}) is not a VAT account, so it is not sent to ZATCA as VAT. The ZATCA total will differ from the invoice total.").format(
					t.idx, t.account_head),
				indicator="orange", title=_("ZATCA"),
			)


# ------------------------------------------------------------------ health / monitor
def company_issues(company: str) -> list:
	"""All template problems for a company: [{doctype, template, level, message}]."""
	accs = vat_accounts(company)
	out = []
	if not accs:
		out.append({"doctype": "Fatoora Settings", "template": "", "level": "warning",
			"message": _("No VAT accounts listed for {0} in Fatoora Settings: every 'On Net Total' tax row is treated as VAT").format(company)})
	for dt in ("Sales Taxes and Charges Template", "Item Tax Template"):
		if not frappe.db.exists("DocType", dt):
			continue
		meta = frappe.get_meta(dt)
		fields = ["name"] + [f for f in ("fatoora_tax_category", "fatoora_exemption_code") if meta.has_field(f)]
		filters = {"company": company}
		if meta.has_field("disabled"):
			filters["disabled"] = 0
		for t in frappe.get_all(dt, filters=filters, fields=fields):
			for lvl, msg in check_template(t.get("fatoora_tax_category"), t.get("fatoora_exemption_code"), template_rows(dt, t.name), accs, dt == "Item Tax Template", charge_account_set(company)):
				out.append({"doctype": dt, "template": t.name, "level": lvl, "message": msg})
	return out


def validate_purchase_template(doc, method=None):
	"""Purchase Taxes and Charges Template: the ZATCA category drives the VAT return boxes."""
	cat, code = letter(doc.get("fatoora_tax_category")), (doc.get("fatoora_exemption_code") or "").strip()
	if code and code in VATEX and cat and VATEX[code][0] != cat:
		frappe.throw(_("Exemption reason {0} belongs to category {1}, not {2}").format(code, VATEX[code][0], cat))
	added = flt(sum(flt(t.rate) for t in doc.get("taxes") or [] if (t.get("add_deduct_tax") or "Add") == "Add" and t.charge_type == SUPPORTED_CHARGE), 2)
	if cat in ("Z", "E", "O") and added > 0:
		frappe.throw(_("Category is {0} but the VAT rate is {1}%").format(doc.fatoora_tax_category, added))
