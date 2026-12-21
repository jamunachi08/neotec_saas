import frappe

from neotec_saas.utils.portal import base_context, public_plans


def get_context(context):
	s = base_context(context, "Sign up")
	if s.platform_role != "Control Plane":
		# redirect rather than 404: Frappe caches 404s per URL, which would hide the page
		# even after this site is switched to Control Plane
		frappe.local.flags.redirect_location = "/"
		raise frappe.Redirect
	context.allow_signup = s.allow_signup
	context.require_mobile = s.require_mobile
	context.default_tenancy = s.default_tenancy_mode or "Dedicated Database"
	context.plans = public_plans()
	from neotec_saas.saas_hub.catalog import public_catalog

	context.catalog = public_catalog(context.plans)
	context.business_types = [
		{"value": v, "en": en, "ar": ar}
		for v, en, ar in (
			("Retail", "Retail", "تجزئة"), ("Wholesale & Distribution", "Wholesale & Distribution", "جملة وتوزيع"),
			("Services", "Services", "خدمات"), ("Manufacturing", "Manufacturing", "تصنيع"),
			("Construction & Contracting", "Construction & Contracting", "إنشاءات ومقاولات"),
			("Restaurants & Cafes", "Restaurants & Cafes", "مطاعم ومقاهي"), ("Healthcare", "Healthcare", "رعاية صحية"),
			("Education", "Education", "تعليم"), ("Other", "Other", "أخرى"),
		)
	]
	context.has_customer = bool(
		context.logged_in and frappe.db.exists("SaaS Customer", {"user": frappe.session.user})
	)
	args = frappe.form_dict
	context.pre_plan = args.get("plan") or ""
	context.pre_cycle = "Yearly" if args.get("cycle") == "Yearly" else "Monthly"
	return context
