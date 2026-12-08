"""Shared context for the portal pages."""

import frappe
from frappe.sessions import get_csrf_token


def base_context(context, title):
	s = frappe.get_cached_doc("SaaS Settings")
	context.no_cache = 1
	context.no_breadcrumbs = 1
	context.title = f"{title} · {s.brand_name or 'Neotec Cloud'}"
	context.brand = s.brand_name or "Neotec Cloud"
	context.brand_ar = s.brand_name_ar or context.brand
	context.root_domain = s.root_domain or ""
	context.terms_url = s.terms_url or "#"
	context.privacy_url = s.privacy_url or "#"
	context.support_email = s.support_email or ""
	context.vat_rate = s.vat_rate or 15
	context.prices_include_vat = s.prices_include_vat
	context.is_control_plane = s.platform_role == "Control Plane"
	context.user = frappe.session.user
	context.logged_in = frappe.session.user != "Guest"
	context.csrf = get_csrf_token() if context.logged_in else ""
	lang = (getattr(frappe.local, "lang", None) or "en")[:2]
	context.ns_lang = "ar" if lang == "ar" else "en"
	return s


def public_plans():
	return frappe.get_all(
		"SaaS Plan",
		filters={"enabled": 1, "is_public": 1},
		fields=["*"],
		order_by="sort_order asc, monthly_price asc",
	)
