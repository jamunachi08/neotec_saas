"""KSA VAT Return: the ZATCA return boxes 1-16 for a company and period, with a check against the ledger."""

import frappe
from frappe import _
from frappe.utils import flt

from neotec_saas.saas_fatoora.vat_return import LABELS, collect


def execute(filters=None):
	f = frappe._dict(filters or {})
	if not (f.company and f.from_date and f.to_date):
		return columns(), []
	res = collect(f.company, f.from_date, f.to_date, flt(f.corrections), flt(f.credit_carried_forward))
	if abs(flt(f.corrections)) > 5000:
		frappe.msgprint(_("Box 14 only accepts corrections between SAR -5,000 and 5,000. Larger errors need a corrected return."), indicator="orange")
	lang_ar = (frappe.local.lang or "en").startswith("ar")
	rows = []

	def box(n, section=None, bold=False):
		en, ar = LABELS[n]
		b = res["boxes"][n]
		rows.append({"box": str(n), "description": ar if lang_ar else en, "amount": b["amount"] if n <= 12 else None,
			"adjustment": b["adjustment"] if n <= 12 else None, "vat": b["vat"] if n not in (2, 3, 4, 5, 10, 11) else None, "bold": int(bold), "indent": 0})

	def info(label, amount=None, vat=None, indent=1):
		rows.append({"box": "", "description": label, "amount": amount, "vat": vat, "indent": indent, "info": 1})

	rows.append({"box": "", "description": _("VAT on sales"), "bold": 1, "section": 1})
	for n in (1, 2, 3, 4, 5):
		box(n)
	box(6, bold=True)
	if res["info"]["reverse_charge_vat"]:
		info(_("Box 1 VAT includes reverse charge VAT"), vat=res["info"]["reverse_charge_vat"])
	rows.append({"box": "", "description": _("VAT on purchases"), "bold": 1, "section": 1})
	for n in (7, 8, 9, 10, 11):
		box(n)
	box(12, bold=True)
	for n in (13, 14, 15):
		box(n)
	box(16, bold=True)

	rows.append({"box": "", "description": _("Not in the return"), "bold": 1, "section": 1})
	i = res["info"]
	info(_("Out of scope sales"), i["sales_out_of_scope"])
	info(_("Out of scope purchases"), i["purchases_out_of_scope"])
	if i["sales_unclassified"] or i["purchases_unclassified"]:
		info(_("0% sales with no ZATCA category - fix the tax template or item"), i["sales_unclassified"])
		info(_("0% purchases with no ZATCA category - fix the tax template or item"), i["purchases_unclassified"])
	if i.get("note"):
		info(i["note"])

	rows.append({"box": "", "description": _("Check against the ledger"), "bold": 1, "section": 1})
	led = res["ledger"]
	if led["has_output"]:
		info(_("Output VAT in the ledger"), vat=led["output"])
		info(_("Difference (box 6 VAT - ledger)"), vat=flt(res["boxes"][6]["vat"] - led["output"], 2))
	if led["has_input"]:
		info(_("Input VAT in the ledger"), vat=led["input"])
		info(_("Difference (box 12 VAT - ledger)"), vat=flt(res["boxes"][12]["vat"] - led["input"], 2))

	if f.show_invoices:
		rows.append({"box": "", "description": _("Invoices by box"), "bold": 1, "section": 1})
		agg = {}
		for ln in res["lines"]:
			k = (str(ln["box"]), ln["voucher_type"], ln["voucher"])
			a = agg.setdefault(k, {"amount": 0, "vat": 0, "adjustment": ln["adjustment"]})
			a["amount"] += ln["amount"]
			a["vat"] += ln["vat"]
		for (b, vt, v), a in sorted(agg.items(), key=lambda x: (len(x[0][0]), x[0][0], x[0][2])):
			label = {"out_of_scope": _("Out of scope"), "unclassified": _("No ZATCA category")}.get(b, b)
			rows.append({"box": label, "description": "", "voucher_type": vt, "voucher": v, "indent": 1,
				"amount": None if a["adjustment"] else flt(a["amount"], 2), "adjustment": flt(a["amount"], 2) if a["adjustment"] else None, "vat": flt(a["vat"], 2)})
	return columns(), rows


def columns():
	return [
		{"fieldname": "box", "label": _("Box"), "fieldtype": "Data", "width": 70},
		{"fieldname": "description", "label": _("Description"), "fieldtype": "Data", "width": 430},
		{"fieldname": "amount", "label": _("Amount (SAR)"), "fieldtype": "Currency", "width": 150},
		{"fieldname": "adjustment", "label": _("Adjustment (SAR)"), "fieldtype": "Currency", "width": 150},
		{"fieldname": "vat", "label": _("VAT Amount (SAR)"), "fieldtype": "Currency", "width": 150},
		{"fieldname": "voucher_type", "label": _("Type"), "fieldtype": "Data", "width": 120, "hidden": 0},
		{"fieldname": "voucher", "label": _("Invoice"), "fieldtype": "Dynamic Link", "options": "voucher_type", "width": 170},
	]
