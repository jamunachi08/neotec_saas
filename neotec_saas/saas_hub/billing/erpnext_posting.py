"""Mirror a paid SaaS Invoice into ERPNext (Customer, Sales Invoice, Payment Entry).

The Sales Invoice then flows through the Fatoora hooks, so the platform's own
VAT invoices are cleared/reported to ZATCA too.
"""

import frappe
from frappe import _
from frappe.utils import flt, nowdate


def _ensure_customer(sc, company):
	name = frappe.db.get_value("Customer", {"nsaas_customer": sc.name}, "name") if frappe.db.has_column("Customer", "nsaas_customer") else None
	name = name or frappe.db.get_value("Customer", {"customer_name": sc.company_name or sc.full_name}, "name")
	if name:
		return name
	cust = frappe.get_doc(
		{
			"doctype": "Customer",
			"customer_name": sc.company_name or sc.full_name,
			"customer_type": "Company" if sc.vat_number else "Individual",
			"customer_group": frappe.db.get_single_value("Selling Settings", "customer_group") or "All Customer Groups",
			"territory": frappe.db.get_single_value("Selling Settings", "territory") or "All Territories",
			"tax_id": sc.vat_number,
			"email_id": sc.email,
			"mobile_no": sc.mobile,
		}
	)
	if frappe.db.has_column("Customer", "nsaas_customer"):
		cust.nsaas_customer = sc.name
	cust.insert(ignore_permissions=True)
	return cust.name


def post_invoice(invoice: str):
	s = frappe.get_single("SaaS Settings")
	inv = frappe.get_doc("SaaS Invoice", invoice)
	if inv.erpnext_invoice or not (s.erpnext_company and s.erpnext_item):
		return
	try:
		sc = frappe.get_doc("SaaS Customer", inv.customer)
		customer = _ensure_customer(sc, s.erpnext_company)
		si = frappe.new_doc("Sales Invoice")
		si.update(
			{
				"company": s.erpnext_company,
				"customer": customer,
				"posting_date": nowdate(),
				"due_date": nowdate(),
				"currency": inv.currency or "SAR",
				"remarks": f"SaaS {inv.name}",
			}
		)
		si.append(
			"items",
			{
				"item_code": s.erpnext_item,
				"qty": 1,
				"rate": flt(inv.net_total),
				"description": "; ".join(i.description for i in inv.items),
			},
		)
		if s.erpnext_tax_template:
			si.taxes_and_charges = s.erpnext_tax_template
			si.set_taxes()
		si.set_missing_values()
		si.insert(ignore_permissions=True)
		si.submit()
		if s.erpnext_mode_of_payment:
			from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

			pe = get_payment_entry("Sales Invoice", si.name)
			pe.mode_of_payment = s.erpnext_mode_of_payment
			pe.reference_no = inv.name
			pe.reference_date = nowdate()
			pe.insert(ignore_permissions=True)
			pe.submit()
		inv.db_set("erpnext_invoice", si.name)
	except Exception:
		frappe.log_error(title=_("SaaS -> ERPNext posting failed for {0}").format(invoice))
