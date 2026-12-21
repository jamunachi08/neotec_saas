"""v1.4: VAT accounts get a type. Existing rows were output VAT (the only kind before)."""

import frappe


def execute():
	if frappe.db.has_column("Fatoora VAT Account", "vat_type"):
		frappe.db.sql("update `tabFatoora VAT Account` set vat_type = 'Output' where ifnull(vat_type, '') = ''")
