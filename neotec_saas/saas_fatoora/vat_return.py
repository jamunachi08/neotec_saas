"""KSA VAT return (ZATCA form, boxes 1-16) from submitted Sales and Purchase Invoices.

classify_sale / classify_purchase / compute are pure (offline-tested); collect() reads the site.

Boxes
  1 Standard rated sales             7 Standard rated domestic purchases
  2 Private healthcare / education   8 Imports subject to VAT paid at customs
    / first house sales to citizens  9 Imports subject to VAT accounted for through reverse charge
  3 Zero rated domestic sales       10 Zero rated purchases
  4 Exports                         11 Exempt purchases
  5 Exempt sales                    12 Total purchases
  6 Total sales                     13 Total VAT due for current period
                                    14 Corrections from previous period (between SAR +/-5,000)
                                    15 VAT credit carried forward from previous period(s)
                                    16 Net VAT due (or claim)

Credit notes and debit notes go to the Adjustment column; the VAT column is net of adjustments.
Reverse charge: the self-assessed output VAT is added to the VAT of box 1 and the same VAT is
claimed in box 9, so the net effect is nil.
"""

import json

import frappe
from frappe import _
from frappe.utils import flt

from .zatca.constants import VATEX

LABELS = {
	1: ("Standard rated sales", "المبيعات الخاضعة للنسبة الأساسية"),
	2: ("Private healthcare / private education / first house sales to citizens", "الخدمات الصحية الخاصة / التعليم الأهلي / المسكن الأول للمواطنين"),
	3: ("Zero rated domestic sales", "المبيعات المحلية الخاضعة لنسبة الصفر"),
	4: ("Exports", "الصادرات"),
	5: ("Exempt sales", "المبيعات المعفاة"),
	6: ("Total sales", "إجمالي المبيعات"),
	7: ("Standard rated domestic purchases", "المشتريات المحلية الخاضعة للنسبة الأساسية"),
	8: ("Imports subject to VAT paid at customs", "الاستيرادات الخاضعة لضريبة القيمة المضافة التي تدفع في الجمارك"),
	9: ("Imports subject to VAT accounted for through reverse charge mechanism", "الاستيرادات الخاضعة للضريبة وتطبق عليها آلية الاحتساب العكسي"),
	10: ("Zero rated purchases", "المشتريات الخاضعة لنسبة الصفر"),
	11: ("Exempt purchases", "المشتريات المعفاة"),
	12: ("Total purchases", "إجمالي المشتريات"),
	13: ("Total VAT due for current period", "إجمالي ضريبة القيمة المضافة المستحقة عن الفترة الحالية"),
	14: ("Corrections from previous period (between SAR ±5,000)", "تصحيحات من الفترة السابقة (بين ±5,000 ريال)"),
	15: ("VAT credit carried forward from previous period(s)", "ضريبة القيمة المضافة المرحلة من الفترة / الفترات السابقة"),
	16: ("Net VAT due (or claim)", "صافي الضريبة المستحقة (أو المطالب بها)"),
}
CITIZEN_CODES = {"VATEX-SA-EDU", "VATEX-SA-HEA"}
EXPORT_CODES = {"VATEX-SA-32", "VATEX-SA-33"}
SALES_BOXES, PURCHASE_BOXES = (1, 2, 3, 4, 5), (7, 8, 9, 10, 11)


# ------------------------------------------------------------------ pure
def classify_sale(pct: float, code: str | None, export: bool = False) -> str | int:
	"""Box for a sales line, or 'out_of_scope' / 'unclassified'."""
	if flt(pct) > 0:
		return 1
	code = (code or "").strip()
	if code in CITIZEN_CODES:
		return 2
	if code in EXPORT_CODES:
		return 4
	cat = VATEX.get(code, (None,))[0]
	if cat == "Z":
		return 4 if export else 3
	if cat == "E":
		return 5
	if cat == "O":
		return "out_of_scope"
	return 4 if export else "unclassified"


def classify_purchase(pct: float, category: str | None, reverse_charge=False, customs=False) -> str | int:
	"""Box for a purchase line. category: S / Z / E / O letter (may be empty)."""
	if reverse_charge:
		return 9
	if customs:
		return 8
	if flt(pct) > 0:
		return 7
	return {"Z": 10, "E": 11, "O": "out_of_scope", "S": "unclassified"}.get(category or "", "unclassified")


def compute(sales: list, purchases: list, corrections: float = 0, carried: float = 0) -> dict:
	"""sales / purchases: [{box, amount, vat, adjustment (bool)}] with signed amounts (credit notes negative).
	-> {boxes: {n: {amount, adjustment, vat}}, info: {...}}"""
	boxes = {n: {"amount": 0.0, "adjustment": 0.0, "vat": 0.0} for n in range(1, 17)}
	info = {"sales_out_of_scope": 0.0, "sales_unclassified": 0.0, "purchases_out_of_scope": 0.0, "purchases_unclassified": 0.0,
		"reverse_charge_vat": 0.0, "unclassified_lines": 0}
	for side, rows in (("sales", sales), ("purchases", purchases)):
		for r in rows:
			b = r["box"]
			if isinstance(b, str):
				info[f"{side}_{b}"] += flt(r["amount"])
				if b == "unclassified":
					info["unclassified_lines"] += 1
				continue
			boxes[b]["adjustment" if r.get("adjustment") else "amount"] += flt(r["amount"])
			boxes[b]["vat"] += flt(r.get("vat"))
	info["reverse_charge_vat"] = flt(boxes[9]["vat"], 2)
	boxes[1]["vat"] += boxes[9]["vat"]
	for total, parts in ((6, SALES_BOXES), (12, PURCHASE_BOXES)):
		for k in ("amount", "adjustment", "vat"):
			boxes[total][k] = sum(boxes[p][k] for p in parts)
	boxes[13]["vat"] = boxes[6]["vat"] - boxes[12]["vat"]
	boxes[14]["vat"] = flt(corrections)
	boxes[15]["vat"] = flt(carried)
	boxes[16]["vat"] = boxes[13]["vat"] + boxes[14]["vat"] - boxes[15]["vat"]
	for n in boxes:
		for k in boxes[n]:
			boxes[n][k] = flt(boxes[n][k], 2)
	for k in info:
		info[k] = flt(info[k], 2) if k != "unclassified_lines" else info[k]
	return {"boxes": boxes, "info": info}


def line_pct(base_rates: dict, item_tax_rate: str | None) -> float:
	"""VAT % of a line: the invoice's VAT rows, overridden per account by the item's tax template."""
	rates = dict(base_rates)
	if item_tax_rate:
		try:
			for acc, r in json.loads(item_tax_rate).items():
				if acc in rates:
					rates[acc] = flt(r)
		except ValueError:
			pass
	return flt(sum(rates.values()), 2)


# ------------------------------------------------------------------ site
def _tax_rows(doctype: str, names: list) -> dict:
	out = {}
	if not names:
		return out
	child = "Sales Taxes and Charges" if doctype == "Sales Invoice" else "Purchase Taxes and Charges"
	fields = ["parent", "account_head", "rate", "charge_type", "base_tax_amount_after_discount_amount as base_amount"]
	if doctype == "Purchase Invoice":
		fields.append("add_deduct_tax")
	for r in frappe.get_all(child, filters={"parent": ["in", names], "parenttype": doctype}, fields=fields, order_by="idx"):
		out.setdefault(r.parent, []).append(r)
	return out


def _sales_lines(company, from_date, to_date, output, charges):
	from .tax_setup import letter

	inv = frappe.get_all("Sales Invoice", filters={"company": company, "docstatus": 1, "posting_date": ["between", [from_date, to_date]]},
		fields=["name", "is_return", "is_debit_note", "taxes_and_charges", "fatoora_export", "fatoora_exemption_code"])
	if not inv:
		return []
	by = {i.name: i for i in inv}
	taxes = _tax_rows("Sales Invoice", list(by))
	tpl_code = {}
	lines = []
	items = frappe.get_all("Sales Invoice Item", filters={"parent": ["in", list(by)], "parenttype": "Sales Invoice"},
		fields=["parent", "base_net_amount", "item_tax_rate", "item_tax_template"])
	for it in items:
		i = by[it.parent]
		base = {}
		for t in taxes.get(i.name, []):
			if t.charge_type in ("On Net Total", "On Previous Row Total") and t.account_head not in charges and (not output or t.account_head in output):
				base[t.account_head] = base.get(t.account_head, 0) + flt(t.rate)
		pct = line_pct(base, it.item_tax_rate)
		code = None
		if pct <= 0:
			if it.item_tax_template:
				code = frappe.get_cached_value("Item Tax Template", it.item_tax_template, "fatoora_exemption_code")
			code = code or i.fatoora_exemption_code
			if not code and i.taxes_and_charges:
				if i.taxes_and_charges not in tpl_code:
					tpl_code[i.taxes_and_charges] = frappe.get_cached_value("Sales Taxes and Charges Template", i.taxes_and_charges, "fatoora_exemption_code")
				code = tpl_code[i.taxes_and_charges]
		amount = flt(it.base_net_amount)
		lines.append({"box": classify_sale(pct, code, bool(i.fatoora_export)), "amount": amount, "vat": amount * pct / 100,
			"adjustment": bool(i.is_return or i.is_debit_note), "voucher_type": "Sales Invoice", "voucher": i.name})
	# document charges (freight, delivery) on charge accounts
	for name, rows in taxes.items():
		i = by[name]
		std = sum(flt(t.rate) for t in rows if t.charge_type == "On Net Total" and t.account_head not in charges and (not output or t.account_head in output))
		for t in rows:
			cfg = charges.get(t.account_head)
			if not cfg or not flt(t.base_amount):
				continue
			cat = letter(cfg.vat_category) or "S"
			pct = std if cat == "S" else 0
			lines.append({"box": classify_sale(pct, cfg.exemption_code if cat != "S" else None, bool(i.fatoora_export)), "amount": flt(t.base_amount),
				"vat": flt(t.base_amount) * pct / 100, "adjustment": bool(i.is_return or i.is_debit_note), "voucher_type": "Sales Invoice", "voucher": name})
	return lines


def _purchase_lines(company, from_date, to_date, output, inputs):
	from .tax_setup import letter

	inv = frappe.get_all("Purchase Invoice", filters={"company": company, "docstatus": 1, "posting_date": ["between", [from_date, to_date]]},
		fields=["name", "is_return", "taxes_and_charges", "fatoora_customs_import"])
	if not inv:
		return []
	by = {i.name: i for i in inv}
	taxes = _tax_rows("Purchase Invoice", list(by))
	tpl_cat = {}
	lines = []
	items = frappe.get_all("Purchase Invoice Item", filters={"parent": ["in", list(by)], "parenttype": "Purchase Invoice"},
		fields=["parent", "base_net_amount", "item_tax_rate", "item_tax_template"])
	for it in items:
		i = by[it.parent]
		rows = taxes.get(i.name, [])
		base = {}
		for t in rows:
			if t.charge_type == "On Net Total" and (t.add_deduct_tax or "Add") == "Add" and (t.account_head in inputs if inputs else t.account_head not in output):
				base[t.account_head] = base.get(t.account_head, 0) + flt(t.rate)
		rc = any((t.add_deduct_tax or "Add") == "Deduct" and (t.account_head in output if output else True) for t in rows)
		pct = line_pct(base, it.item_tax_rate)
		cat = ""
		if pct <= 0:
			if it.item_tax_template:
				cat = letter(frappe.get_cached_value("Item Tax Template", it.item_tax_template, "fatoora_tax_category"))
			if not cat and i.taxes_and_charges:
				if i.taxes_and_charges not in tpl_cat:
					tpl_cat[i.taxes_and_charges] = letter(frappe.get_cached_value("Purchase Taxes and Charges Template", i.taxes_and_charges, "fatoora_tax_category"))
				cat = tpl_cat[i.taxes_and_charges]
		amount = flt(it.base_net_amount)
		lines.append({"box": classify_purchase(pct, cat, rc, bool(i.fatoora_customs_import)), "amount": amount, "vat": amount * pct / 100,
			"adjustment": bool(i.is_return), "voucher_type": "Purchase Invoice", "voucher": i.name})
	return lines


def ledger_vat(company, from_date, to_date, accounts: set, side: str) -> float:
	"""Output VAT (credit - debit) or input VAT (debit - credit) posted in the period."""
	if not accounts:
		return 0.0
	sign = "credit - debit" if side == "output" else "debit - credit"
	v = frappe.db.sql(
		f"""select sum({sign}) from `tabGL Entry` where company=%s and account in %s and posting_date between %s and %s
		and ifnull(is_cancelled, 0) = 0""", (company, tuple(accounts), from_date, to_date))
	return flt(v[0][0] if v else 0, 2)


def collect(company, from_date, to_date, corrections=0, carried=0) -> dict:
	from .mapper import charge_accounts
	from .tax_setup import input_vat_accounts, vat_accounts

	output, inputs = vat_accounts(company), input_vat_accounts(company)
	charges = charge_accounts(company)
	sales = _sales_lines(company, from_date, to_date, output, charges)
	purchases = _purchase_lines(company, from_date, to_date, output, inputs)
	res = compute(sales, purchases, corrections, carried)
	res["lines"] = sales + purchases
	res["ledger"] = {"output": ledger_vat(company, from_date, to_date, output, "output"), "input": ledger_vat(company, from_date, to_date, inputs, "input"),
		"has_output": bool(output), "has_input": bool(inputs)}
	if not inputs:
		res["info"]["note"] = _("No input VAT accounts are listed in Fatoora Settings: purchase VAT is taken from every tax row that adds tax.")
	return res
