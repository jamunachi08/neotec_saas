"""Shared context for the portal pages: brand, theme, editable website content, offers."""

import frappe
from frappe.sessions import get_csrf_token
from frappe.utils import flt

FONT_STACK = '"{font}", "IBM Plex Sans Arabic", system-ui, -apple-system, "Segoe UI", sans-serif'


def _website():
	try:
		return frappe.get_cached_doc("SaaS Website")
	except Exception:
		return frappe._dict(links=[], features=[], steps=[], faq=[])


def theme_css(w) -> str:
	p = w.get("primary_color") or "#0f766e"
	css = (
		":root{"
		f"--ns-brand:{p};"
		f"--ns-brand-dark:color-mix(in srgb,{p} 78%,#000);"
		f"--ns-brand-soft:color-mix(in srgb,{p} 16%,#fff);"
		f"--ns-gold:{w.get('accent_color') or '#b45309'};"
		f"--ns-bg:{w.get('background_color') or '#f8fafc'};"
		f"--ns-ink:{w.get('text_color') or '#0f172a'};"
		f"--ns-card:{w.get('card_color') or '#ffffff'};"
		f"--ns-radius:{int(w.get('radius') or 14)}px;"
		"}"
		f".ns-body{{font-family:{FONT_STACK.format(font=w.get('font') or 'IBM Plex Sans Arabic')}}}"
	)
	return css


def font_url(w) -> str:
	fam = (w.get("font") or "IBM Plex Sans Arabic").replace(" ", "+")
	return f"https://fonts.googleapis.com/css2?family={fam}:wght@400;500;600;700&display=swap"


def base_context(context, title):
	s = frappe.get_cached_doc("SaaS Settings")
	w = _website()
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
	# website & theme
	context.site = w
	context.theme_css = theme_css(w)
	context.font_url = font_url(w)
	context.logo = w.get("logo")
	context.favicon = w.get("favicon")
	context.custom_css = w.get("custom_css") or ""
	context.head_html = w.get("head_html") or ""
	context.meta_en = w.get("meta_description_en") or ""
	context.header_links = [l for l in (w.get("links") or []) if l.location == "Header"]
	context.footer_links = [l for l in (w.get("links") or []) if l.location == "Footer"]
	context.footer_text_en = w.get("footer_text_en") or ""
	context.footer_text_ar = w.get("footer_text_ar") or context.footer_text_en
	ann = []
	if w.get("show_announcement") and (w.get("announcement_en") or w.get("announcement_ar")):
		ann.append({"en": w.announcement_en or w.announcement_ar, "ar": w.announcement_ar or w.announcement_en, "link": w.get("announcement_link")})
	if context.is_control_plane:
		try:
			from neotec_saas.saas_hub.billing.engine import active_offers

			for o in active_offers():
				if o.show_banner and (o.banner_en or o.banner_ar):
					ann.append({"en": o.banner_en or o.banner_ar, "ar": o.banner_ar or o.banner_en, "link": "/saas#pricing"})
		except Exception:
			pass
	context.announcements = ann
	return s


def public_plans(with_offers=True):
	plans = frappe.get_all(
		"SaaS Plan",
		filters={"enabled": 1, "is_public": 1},
		fields=["*"],
		order_by="sort_order asc, monthly_price asc",
	)
	if with_offers:
		from neotec_saas.saas_hub.billing.engine import active_offers, best_offer

		offers = active_offers()
		for p in plans:
			for cycle, price in (("Monthly", p.monthly_price), ("Yearly", p.yearly_price)):
				o, amt = best_offer(p.name, cycle, flt(price), True, offers)
				key = cycle.lower()
				p[f"offer_{key}_price"] = flt(price) - amt if o else None
				p[f"offer_{key}_badge_en"] = (o.badge_en or o.offer_name) if o else ""
				p[f"offer_{key}_badge_ar"] = (o.badge_ar or o.badge_en or o.offer_name) if o else ""
	return plans
