import re

import frappe

from neotec_saas.utils.portal import base_context


def get_context(context):
	base_context(context, "Payment")
	args = frappe.form_dict
	pay = frappe.db.get_value("SaaS Payment", args.get("payment"), ["name", "gateway_reference", "amount", "status"], as_dict=True)
	if not pay or pay.gateway_reference != args.get("checkout") or pay.status not in ("Initiated", "Pending"):
		frappe.throw(frappe._("Payment link is invalid or already used"), frappe.PageDoesNotExistError)
	context.payment = pay
	context.checkout_id = re.sub(r"[^A-Za-z0-9.\-]", "", pay.gateway_reference)
	context.brands = re.sub(r"[^A-Z ]", "", (args.get("brands") or "VISA MASTER").replace("+", " ").upper())
	context.widget_host = "https://eu-test.oppwa.com" if args.get("test") == "1" else "https://eu-prod.oppwa.com"
	context.return_url = f"/api/method/neotec_saas.saas_hub.api.billing.payment_return?payment={pay.name}"
	return context
