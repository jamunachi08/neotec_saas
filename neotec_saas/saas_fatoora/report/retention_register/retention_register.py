"""Retention Register: retention withheld on Sales Invoices, when it falls due, and how much the
customer still owes on the retention account."""

import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate


def execute(filters=None):
	f = frappe._dict(filters or {})
	cond = {"docstatus": 1, "fatoora_retention_amount": [">", 0]}
	if f.company:
		cond["company"] = f.company
	if f.customer:
		cond["customer"] = f.customer
	if f.from_date and f.to_date:
		cond["posting_date"] = ["between", [f.from_date, f.to_date]]
	rows = frappe.get_all("Sales Invoice", filters=cond, order_by="posting_date asc",
		fields=["name", "posting_date", "company", "customer", "project", "currency", "grand_total", "fatoora_retention_percent",
			"fatoora_retention_amount", "fatoora_retention_due_date", "fatoora_retention_entry", "conversion_rate"])
	from neotec_saas.saas_fatoora.retention import account_for

	balances = {}
	today = getdate(nowdate())
	for r in rows:
		acc = account_for(r.company)
		key = (r.company, r.customer)
		if acc and key not in balances:
			if frappe.get_cached_value("Account", acc, "account_type") == "Receivable":
				v = frappe.db.sql("""select sum(debit - credit) from `tabGL Entry` where account=%s and party_type='Customer' and party=%s
					and ifnull(is_cancelled, 0) = 0""", (acc, r.customer))
				balances[key] = flt(v[0][0] if v else 0, 2)
			else:
				balances[key] = None
		r.base_retention = flt(r.fatoora_retention_amount * (flt(r.conversion_rate) or 1), 2)
		r.customer_retention_balance = balances.get(key)
		due = getdate(r.fatoora_retention_due_date) if r.fatoora_retention_due_date else None
		r.status = _("No due date") if not due else (_("Due") if due <= today else _("Not due"))
		r.days_to_due = (due - today).days if due else None
	if f.status:
		rows = [r for r in rows if r.status == _(f.status)]
	return columns(), rows


def columns():
	return [
		{"fieldname": "name", "label": _("Invoice"), "fieldtype": "Link", "options": "Sales Invoice", "width": 160},
		{"fieldname": "posting_date", "label": _("Date"), "fieldtype": "Date", "width": 100},
		{"fieldname": "customer", "label": _("Customer"), "fieldtype": "Link", "options": "Customer", "width": 180},
		{"fieldname": "project", "label": _("Project"), "fieldtype": "Link", "options": "Project", "width": 130},
		{"fieldname": "grand_total", "label": _("Invoice Total"), "fieldtype": "Currency", "options": "currency", "width": 130},
		{"fieldname": "fatoora_retention_percent", "label": _("Retention %"), "fieldtype": "Percent", "width": 90},
		{"fieldname": "fatoora_retention_amount", "label": _("Retention"), "fieldtype": "Currency", "options": "currency", "width": 120},
		{"fieldname": "base_retention", "label": _("Retention (company currency)"), "fieldtype": "Currency", "width": 140},
		{"fieldname": "fatoora_retention_due_date", "label": _("Due Date"), "fieldtype": "Date", "width": 100},
		{"fieldname": "days_to_due", "label": _("Days To Due"), "fieldtype": "Int", "width": 90},
		{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 100},
		{"fieldname": "fatoora_retention_entry", "label": _("Journal Entry"), "fieldtype": "Link", "options": "Journal Entry", "width": 140},
		{"fieldname": "customer_retention_balance", "label": _("Customer Retention Balance"), "fieldtype": "Currency", "width": 150},
		{"fieldname": "currency", "label": _("Currency"), "fieldtype": "Link", "options": "Currency", "hidden": 1},
	]
