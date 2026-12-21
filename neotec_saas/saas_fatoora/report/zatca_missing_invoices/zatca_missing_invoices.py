"""ZATCA Missing Invoices: submitted invoices that ZATCA has not accepted - no record at all, waiting, failed or rejected."""

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, get_datetime, getdate, now_datetime

from neotec_saas.saas_fatoora.monitor import ACCEPTED


def execute(filters=None):
	f = frappe._dict(filters or {})
	f.from_date, f.to_date = getdate(f.from_date), getdate(f.to_date)
	now = now_datetime()
	data = []
	for dt in ("Sales Invoice", "POS Invoice", "Purchase Invoice"):
		if not frappe.db.exists("DocType", dt) or not frappe.get_meta(dt).has_field("fatoora_status"):
			continue
		extra = "and ifnull(si.is_consolidated, 0) = 0" if frappe.get_meta(dt).has_field("is_consolidated") else ""
		if frappe.get_meta(dt).has_field("fatoora_pmm"):
			extra += " and ifnull(si.fatoora_pmm, 0) = 0"
		party = "si.customer"
		if dt == "Purchase Invoice":
			extra += " and ifnull(si.fatoora_self_billed, 0) = 1"
			party = "si.supplier as customer"
		comp = "and si.company = %(company)s" if f.company else ""
		for r in frappe.db.sql(
			f"""select si.name, si.company, si.posting_date, si.posting_time, {party}, si.grand_total, si.base_total_taxes_and_charges vat,
				si.fatoora_status, si.fatoora_invoice, fi.invoice_kind, fi.attempts, fi.last_message, fi.report_deadline
			from `tab{dt}` si left join `tabFatoora Invoice` fi on fi.name = si.fatoora_invoice
			where si.docstatus = 1 and si.posting_date between %(from_date)s and %(to_date)s {comp} {extra}
			and ifnull(si.fatoora_status, '') not in %(ok)s order by si.posting_date, si.name""",
			dict(f, ok=(*ACCEPTED, "Phase 1")), as_dict=True):
			if r.fatoora_status and not cint(f.include_waiting):
				continue
			issued = get_datetime(f"{r.posting_date} {r.posting_time or '00:00:00'}")
			deadline = r.report_deadline or (add_to_date(issued, hours=24) if r.invoice_kind == "Simplified" else None)
			r.update({
				"doctype_": dt,
				"problem": _("No ZATCA record") if not r.fatoora_status else _(r.fatoora_status),
				"age_hours": round((now - issued).total_seconds() / 3600, 1),
				"overdue": 1 if deadline and get_datetime(deadline) < now else 0,
			})
			data.append(r)
	columns = [
		{"fieldname": "doctype_", "label": _("Type"), "fieldtype": "Data", "width": 100},
		{"fieldname": "name", "label": _("Invoice"), "fieldtype": "Dynamic Link", "options": "doctype_", "width": 160},
		{"fieldname": "company", "label": _("Company"), "fieldtype": "Link", "options": "Company", "width": 150},
		{"fieldname": "posting_date", "label": _("Date"), "fieldtype": "Date", "width": 100},
		{"fieldname": "customer", "label": _("Customer"), "fieldtype": "Link", "options": "Customer", "width": 150},
		{"fieldname": "grand_total", "label": _("Total"), "fieldtype": "Currency", "width": 110},
		{"fieldname": "vat", "label": _("VAT"), "fieldtype": "Currency", "width": 100},
		{"fieldname": "problem", "label": _("Problem"), "fieldtype": "Data", "width": 140},
		{"fieldname": "invoice_kind", "label": _("Kind"), "fieldtype": "Data", "width": 90},
		{"fieldname": "age_hours", "label": _("Age (hours)"), "fieldtype": "Float", "width": 100},
		{"fieldname": "overdue", "label": _("Past 24h Deadline"), "fieldtype": "Check", "width": 120},
		{"fieldname": "attempts", "label": _("Attempts"), "fieldtype": "Int", "width": 80},
		{"fieldname": "last_message", "label": _("Last Message"), "fieldtype": "Data", "width": 300},
		{"fieldname": "fatoora_invoice", "label": _("ZATCA Record"), "fieldtype": "Link", "options": "Fatoora Invoice", "width": 140},
	]
	return columns, data
