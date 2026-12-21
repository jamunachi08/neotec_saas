"""ZATCA VAT Reconciliation: VAT on submitted ERPNext invoices vs VAT accepted by ZATCA, per day / month / company."""

import frappe
from frappe import _
from frappe.utils import flt, getdate

from neotec_saas.saas_fatoora.monitor import ACCEPTED


def execute(filters=None):
	f = frappe._dict(filters or {})
	f.from_date, f.to_date = getdate(f.from_date), getdate(f.to_date)
	group = f.group_by or "Day"
	key = {"Day": "posting_date", "Month": "date_format(posting_date, '%%Y-%%m')", "Company": "company"}[group]
	comp = "and company = %(company)s" if f.company else ""
	rows = {}

	def bucket(k, c):
		return rows.setdefault((str(k), c), frappe._dict(period=str(k), company=c, erp_invoices=0, erp_vat=0, zatca_records=0,
			vat_accepted=0, vat_waiting=0, vat_rejected=0, vat_phase1=0))

	for dt in ("Sales Invoice", "POS Invoice"):
		if not frappe.db.exists("DocType", dt):
			continue
		extra = "and ifnull(is_consolidated, 0) = 0" if frappe.get_meta(dt).has_field("is_consolidated") else ""
		if frappe.get_meta(dt).has_field("fatoora_pmm"):
			extra += " and ifnull(fatoora_pmm, 0) = 0"
		for r in frappe.db.sql(
			f"""select {key} k, company c, count(*) n, sum(base_total_taxes_and_charges) vat from `tab{dt}`
			where docstatus = 1 and posting_date between %(from_date)s and %(to_date)s {comp} {extra} group by k, c""", f, as_dict=True):
			b = bucket(r.k, r.c)
			b.erp_invoices += r.n
			b.erp_vat += flt(r.vat)
	zkey = key.replace("posting_date", "ifnull(posting_date, date(creation))")
	for r in frappe.db.sql(
		f"""select {zkey} k, company c, status, count(*) n,
			sum(case when invoice_subtype = 'Credit Note' then -vat_total else vat_total end) vat
		from `tabFatoora Invoice` where ifnull(posting_date, date(creation)) between %(from_date)s and %(to_date)s {comp}
		group by k, c, status""", f, as_dict=True):
		b = bucket(r.k, r.c)
		b.zatca_records += r.n
		field = "vat_accepted" if r.status in ACCEPTED else "vat_rejected" if r.status == "Rejected" else "vat_phase1" if r.status == "Phase 1" else "vat_waiting"
		b[field] += flt(r.vat)
	data = []
	for b in sorted(rows.values(), key=lambda x: (x.period, x.company)):
		b.difference = flt(b.erp_vat - b.vat_accepted - b.vat_waiting - b.vat_phase1, 2)
		data.append(b)
	columns = [
		{"fieldname": "period", "label": _(group), "fieldtype": "Data", "width": 110},
		{"fieldname": "company", "label": _("Company"), "fieldtype": "Link", "options": "Company", "width": 180},
		{"fieldname": "erp_invoices", "label": _("ERPNext Invoices"), "fieldtype": "Int", "width": 110},
		{"fieldname": "zatca_records", "label": _("ZATCA Records"), "fieldtype": "Int", "width": 110},
		{"fieldname": "erp_vat", "label": _("VAT in ERPNext"), "fieldtype": "Currency", "width": 130},
		{"fieldname": "vat_accepted", "label": _("VAT Accepted"), "fieldtype": "Currency", "width": 130},
		{"fieldname": "vat_waiting", "label": _("VAT Waiting"), "fieldtype": "Currency", "width": 120},
		{"fieldname": "vat_rejected", "label": _("VAT Rejected"), "fieldtype": "Currency", "width": 120},
		{"fieldname": "vat_phase1", "label": _("VAT Phase 1"), "fieldtype": "Currency", "width": 110},
		{"fieldname": "difference", "label": _("Difference"), "fieldtype": "Currency", "width": 120},
	]
	chart = {
		"data": {"labels": [d.period for d in data][-60:], "datasets": [
			{"name": _("VAT in ERPNext"), "values": [flt(d.erp_vat, 2) for d in data][-60:]},
			{"name": _("VAT Accepted"), "values": [flt(d.vat_accepted, 2) for d in data][-60:]},
		]},
		"type": "line",
	} if group != "Company" else None
	return columns, data, None, chart
