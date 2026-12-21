"""Retention on Sales Invoices (construction and contracting).

The customer withholds part of the invoice until the end of the defects period. VAT is charged on
the full amount and the e-invoice keeps its full totals (ZATCA has no retention element); the
retention is stated in an invoice note and on the printed invoice. On submit a Journal Entry moves
the retention from the customer's balance to the Retention Receivable account, so the invoice's
outstanding is the amount due now.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt


def split(total: float, percent: float = 0, amount: float = 0) -> tuple:
	"""-> (retention, due_now). Percent wins over a typed amount (pure)."""
	total = flt(total, 2)
	ret = flt(total * flt(percent) / 100, 2) if flt(percent) else flt(amount, 2)
	return ret, flt(total - ret, 2)


def note(percent: float, amount: float, currency: str, due_date=None) -> str:
	pct = f"{flt(percent):g}% " if flt(percent) else ""
	due = f" until {due_date}" if due_date else ""
	due_ar = f" حتى {due_date}" if due_date else ""
	return f"Retention {pct}{currency} {flt(amount):,.2f} withheld{due}. / محتجز ضمان {pct}{currency} {flt(amount):,.2f}{due_ar}."


def invoice_total(doc) -> float:
	if not cint(doc.get("disable_rounded_total")) and flt(doc.get("rounded_total")):
		return abs(flt(doc.rounded_total))
	return abs(flt(doc.grand_total))


def account_for(company: str) -> str | None:
	from .monitor import settings

	for r in settings().get("retention_accounts") or []:
		if r.company == company:
			return r.account
	return None


def _posts_entry() -> bool:
	from .monitor import settings

	v = settings().get("post_retention_entry")
	return True if v is None else bool(cint(v))


def validate(doc, method=None):
	if not frappe.get_meta(doc.doctype).has_field("fatoora_retention_amount"):
		return
	if doc.get("is_return"):
		doc.fatoora_retention_percent = doc.fatoora_retention_amount = 0
		doc.fatoora_amount_due_now = 0
		return
	pct = flt(doc.get("fatoora_retention_percent"))
	if pct < 0 or pct >= 100:
		frappe.throw(_("Retention % must be between 0 and 100"))
	ret, due = split(invoice_total(doc), pct, doc.get("fatoora_retention_amount"))
	if ret < 0 or ret > invoice_total(doc):
		frappe.throw(_("Retention cannot be more than the invoice total"))
	doc.fatoora_retention_amount = ret
	doc.fatoora_amount_due_now = due if ret else 0
	if ret and cint(doc.docstatus) == 1 and _posts_entry() and not account_for(doc.company):
		frappe.throw(_("Set the Retention Receivable account for {0} in Fatoora Settings > Retention").format(doc.company))


def on_submit(doc, method=None):
	amt = flt(doc.get("fatoora_retention_amount"))
	if amt <= 0 or doc.get("is_return") or not _posts_entry():
		return
	acc = account_for(doc.company)
	company_cur = frappe.get_cached_value("Company", doc.company, "default_currency")
	if frappe.get_cached_value("Account", acc, "account_currency") not in (None, "", company_cur):
		frappe.throw(_("The Retention Receivable account must be in {0}").format(company_cur))
	conv = flt(doc.conversion_rate) or 1
	party_cur = frappe.get_cached_value("Account", doc.debit_to, "account_currency") or company_cur
	base = flt(amt * conv, 2)
	party_amt = amt if party_cur == doc.currency else base
	cc = doc.get("cost_center") or frappe.get_cached_value("Company", doc.company, "cost_center")
	ret_row = {"account": acc, "debit_in_account_currency": base, "exchange_rate": 1, "cost_center": cc}
	if frappe.get_cached_value("Account", acc, "account_type") == "Receivable":
		ret_row.update(party_type="Customer", party=doc.customer)
	je = frappe.get_doc({
		"doctype": "Journal Entry", "voucher_type": "Journal Entry", "company": doc.company, "posting_date": doc.posting_date,
		"multi_currency": 1 if party_cur != company_cur else 0,
		"user_remark": _("Retention withheld on {0}").format(doc.name) + (_(", due {0}").format(doc.fatoora_retention_due_date) if doc.get("fatoora_retention_due_date") else ""),
		"accounts": [
			{"account": doc.debit_to, "party_type": "Customer", "party": doc.customer, "credit_in_account_currency": party_amt,
				"exchange_rate": conv if party_cur != company_cur else 1, "reference_type": doc.doctype, "reference_name": doc.name, "cost_center": cc},
			ret_row,
		],
	})
	je.flags.ignore_permissions = True
	je.insert()
	je.submit()
	doc.db_set("fatoora_retention_entry", je.name, update_modified=False)


def before_cancel(doc, method=None):
	name = doc.get("fatoora_retention_entry")
	if name and frappe.db.get_value("Journal Entry", name, "docstatus") == 1:
		je = frappe.get_doc("Journal Entry", name)
		je.flags.ignore_permissions = True
		je.cancel()
