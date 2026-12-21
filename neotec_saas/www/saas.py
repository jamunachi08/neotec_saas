import frappe

from neotec_saas.utils.portal import base_context, public_plans


def _lines(text):
	return [x.strip() for x in (text or "").splitlines() if x.strip()]


def get_context(context):
	s = base_context(context, "Pricing")
	if s.platform_role != "Control Plane":
		# redirect rather than 404: Frappe caches 404s per URL, which would hide the page
		# even after this site is switched to Control Plane
		frappe.local.flags.redirect_location = "/"
		raise frappe.Redirect
	plans = public_plans()
	for p in plans:
		p.features_en_list = _lines(p.features_en)
		p.features_ar_list = _lines(p.features_ar) or p.features_en_list
	context.plans = plans
	w = context.site
	en, ar = _lines(w.get("badges_en")), _lines(w.get("badges_ar"))
	context.badges = [{"en": e, "ar": ar[i] if i < len(ar) else e} for i, e in enumerate(en)]
	return context
