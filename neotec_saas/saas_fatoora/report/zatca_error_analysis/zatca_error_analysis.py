"""ZATCA Error Analysis: every error and warning code returned by ZATCA, how often, and the latest example."""

import frappe
from frappe import _
from frappe.utils import getdate

from neotec_saas.saas_fatoora.monitor import aggregate_messages


def execute(filters=None):
	f = frappe._dict(filters or {})
	f.from_date, f.to_date = getdate(f.from_date), getdate(f.to_date)
	comp = "and company = %(company)s" if f.company else ""
	resp = frappe.db.sql(
		f"""select name, reference_name, zatca_response, modified from `tabFatoora Invoice`
		where ifnull(posting_date, date(creation)) between %(from_date)s and %(to_date)s {comp}
		and (status in ('Rejected', 'Failed', 'Cleared with Warnings', 'Reported with Warnings') or ifnull(error_count, 0) > 0 or ifnull(warning_count, 0) > 0)
		order by modified desc limit 20000""", f)
	data = [r for r in aggregate_messages(resp) if not f.type or r["type"] == f.type]
	columns = [
		{"fieldname": "type", "label": _("Type"), "fieldtype": "Data", "width": 90},
		{"fieldname": "code", "label": _("Code"), "fieldtype": "Data", "width": 170},
		{"fieldname": "message", "label": _("Message"), "fieldtype": "Data", "width": 460},
		{"fieldname": "count", "label": _("Count"), "fieldtype": "Int", "width": 80},
		{"fieldname": "last_seen", "label": _("Latest"), "fieldtype": "Datetime", "width": 160},
		{"fieldname": "sample", "label": _("Latest Invoice"), "fieldtype": "Data", "width": 160},
		{"fieldname": "record", "label": _("ZATCA Record"), "fieldtype": "Link", "options": "Fatoora Invoice", "width": 150},
	]
	chart = {"data": {"labels": [(d["code"] or d["message"][:20]) for d in data[:10]], "datasets": [{"name": _("Count"), "values": [d["count"] for d in data[:10]]}]}, "type": "bar"}
	return columns, data, None, chart if data else None
