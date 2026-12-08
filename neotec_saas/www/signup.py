import frappe

from neotec_saas.utils.portal import base_context, public_plans


def get_context(context):
	s = base_context(context, "Sign up")
	if s.platform_role != "Control Plane":
		frappe.throw(frappe._("Page not available"), frappe.PageDoesNotExistError)
	context.allow_signup = s.allow_signup
	context.require_mobile = s.require_mobile
	context.default_tenancy = s.default_tenancy_mode or "Dedicated Database"
	context.plans = public_plans()
	context.has_customer = bool(
		context.logged_in and frappe.db.exists("SaaS Customer", {"user": frappe.session.user})
	)
	args = frappe.form_dict
	context.pre_plan = args.get("plan") or ""
	context.pre_cycle = "Yearly" if args.get("cycle") == "Yearly" else "Monthly"
	return context
