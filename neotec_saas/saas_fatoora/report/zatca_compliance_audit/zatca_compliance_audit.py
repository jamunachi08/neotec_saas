"""ZATCA Compliance Audit: every e-invoice with its ZATCA status, and what needs attention."""

import frappe
from frappe import _
from frappe.utils import flt, get_datetime, now_datetime

OK = ("Cleared", "Cleared with Warnings", "Reported", "Reported with Warnings", "Phase 1")


def execute(filters=None):
	filters = frappe._dict(filters or {})
	columns = [
		{"label": _("Invoice"), "fieldname": "reference_name", "fieldtype": "Dynamic Link", "options": "reference_doctype", "width": 160},
		{"label": _("Reference Type"), "fieldname": "reference_doctype", "fieldtype": "Data", "width": 110, "hidden": 1},
		{"label": _("Date"), "fieldname": "creation", "fieldtype": "Datetime", "width": 150},
		{"label": _("Company"), "fieldname": "company", "fieldtype": "Link", "options": "Company", "width": 150},
		{"label": _("Kind"), "fieldname": "invoice_kind", "fieldtype": "Data", "width": 100},
		{"label": _("Type"), "fieldname": "invoice_subtype", "fieldtype": "Data", "width": 100},
		{"label": _("Status"), "fieldname": "status", "fieldtype": "Data", "width": 160},
		{"label": _("Total With VAT"), "fieldname": "grand_total", "fieldtype": "Currency", "width": 120},
		{"label": _("VAT"), "fieldname": "vat_total", "fieldtype": "Currency", "width": 100},
		{"label": _("ICV"), "fieldname": "icv", "fieldtype": "Int", "width": 70},
		{"label": _("Attempts"), "fieldname": "attempts", "fieldtype": "Int", "width": 80},
		{"label": _("Hours Since Issue"), "fieldname": "hours", "fieldtype": "Float", "precision": 1, "width": 110},
		{"label": _("Attention"), "fieldname": "attention", "fieldtype": "Data", "width": 260},
		{"label": _("ZATCA Record"), "fieldname": "name", "fieldtype": "Link", "options": "Fatoora Invoice", "width": 150},
	]
	cond = {}
	if filters.company:
		cond["company"] = filters.company
	if filters.status:
		cond["status"] = filters.status
	if filters.invoice_kind:
		cond["invoice_kind"] = filters.invoice_kind
	if filters.from_date and filters.to_date:
		cond["creation"] = ["between", [f"{filters.from_date} 00:00:00", f"{filters.to_date} 23:59:59"]]
	rows = frappe.get_all(
		"Fatoora Invoice",
		filters=cond,
		fields=["name", "reference_doctype", "reference_name", "creation", "company", "invoice_kind", "invoice_subtype",
			"status", "grand_total", "vat_total", "icv", "attempts"],
		order_by="creation desc",
		limit=5000,
	)
	now = now_datetime()
	for r in rows:
		r.hours = flt((now - get_datetime(r.creation)).total_seconds() / 3600, 1)
		r.attention = _attention(r)
	if filters.only_attention:
		rows = [r for r in rows if r.attention]

	counts = {}
	for r in rows:
		counts[r.status] = counts.get(r.status, 0) + 1
	summary = [
		{"label": _("E-invoices"), "value": len(rows), "indicator": "Blue"},
		{"label": _("Accepted by ZATCA"), "value": sum(v for k, v in counts.items() if k in OK), "indicator": "Green"},
		{"label": _("Need attention"), "value": sum(1 for r in rows if r.attention), "indicator": "Red"},
		{"label": _("VAT"), "value": sum(flt(r.vat_total) for r in rows), "datatype": "Currency", "indicator": "Blue"},
	]
	chart = {
		"data": {"labels": [_(k) for k in counts], "datasets": [{"name": _("Invoices"), "values": list(counts.values())}]},
		"type": "bar",
		"colors": ["#0f766e"],
	}
	return columns, rows, None, chart, summary


def _attention(r) -> str:
	if r.status == "Rejected":
		return _("Rejected - fix and issue a credit note / new invoice")
	if r.status in ("Pending", "Failed"):
		if r.invoice_kind == "Simplified" and r.hours >= 20:
			return _("Report now - 24-hour B2C reporting window")
		if r.invoice_kind == "Standard":
			return _("Not cleared - do not share with buyer")
		return _("Waiting to be reported")
	if r.status in ("Cleared with Warnings", "Reported with Warnings"):
		return _("Accepted with warnings - review the response")
	return ""
