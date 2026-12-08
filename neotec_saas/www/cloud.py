import frappe

from neotec_saas.utils.portal import base_context


def get_context(context):
	if frappe.session.user == "Guest":
		frappe.local.flags.redirect_location = "/login?redirect-to=/cloud"
		raise frappe.Redirect
	base_context(context, "My account")
	context.bank = None
	bank = frappe.form_dict.get("bank")
	if bank:
		pay = frappe.db.get_value("SaaS Payment", bank, ["name", "customer", "amount", "gateway"], as_dict=True)
		cust = frappe.db.get_value("SaaS Customer", {"user": frappe.session.user}, "name")
		if pay and pay.customer == cust:
			pay.details = frappe.db.get_value("SaaS Payment Gateway", pay.gateway, "bank_details")
			context.bank = pay
	return context
