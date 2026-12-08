import frappe

from neotec_saas.utils.portal import base_context, public_plans


def get_context(context):
	s = base_context(context, "Pricing")
	if s.platform_role != "Control Plane":
		frappe.throw(frappe._("Page not available"), frappe.PageDoesNotExistError)
	plans = public_plans()
	for p in plans:
		p.features_en_list = [f.strip() for f in (p.features_en or "").splitlines() if f.strip()]
		p.features_ar_list = [f.strip() for f in (p.features_ar or "").splitlines() if f.strip()]
	context.plans = plans
	return context
