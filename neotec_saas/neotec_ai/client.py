"""One AI entry point for every Neotec app on a site.

    from neotec_saas.neotec_ai.client import chat
    reply = chat([{"role": "user", "content": "..."}], feature="my_app")
    reply["message"]["content"]

* Managed by control plane: the call is signed with the site's secret and sent to the control
  plane's gateway, which owns the provider key and meters the plan's AI credits.
* Own provider: the site's own key and model are used directly (standalone sites, control plane).
"""

import frappe
from frappe import _
from frappe.utils import cint

from .provider import AIProviderError
from .provider import chat as provider_chat


def ai_mode() -> str:
	try:
		return frappe.get_cached_doc("SaaS Settings").ai_mode or "Off"
	except Exception:
		return "Off"


def is_enabled() -> bool:
	return ai_mode() != "Off"


def _tenant_id(explicit=None):
	if explicit:
		return explicit
	s = frappe.get_cached_doc("SaaS Settings")
	if s.platform_role == "Shared Pool":
		from neotec_saas.saas_tenant.isolation import user_tenant

		return user_tenant()
	return s.tenant_id


def chat(messages: list, tools: list | None = None, feature: str = "chat", vision: bool = False,
		max_tokens: int = 1500, json_mode: bool = False, tenant_id: str | None = None) -> dict:
	"""Returns {"message": {...}, "credits": int, "credits_left": int|None}."""
	mode = ai_mode()
	if mode == "Off":
		frappe.throw(_("Neotec AI is not enabled on this site"))
	s = frappe.get_cached_doc("SaaS Settings")
	if mode == "Own provider":
		key = frappe.get_single("SaaS Settings").get_password("ai_api_key", raise_exception=False)
		if not (s.ai_base_url and key):
			frappe.throw(_("Set the AI provider in SaaS Settings > AI"))
		try:
			res = provider_chat(
				s.ai_base_url, key, (s.ai_vision_model if vision else s.ai_chat_model) or s.ai_chat_model, messages,
				tools=tools, max_tokens=max_tokens, timeout=cint(s.ai_timeout) or 90, json_mode=json_mode,
			)
		except AIProviderError as exc:
			frappe.log_error(title="Neotec AI provider error", message=str(exc))
			frappe.throw(_("The AI service is busy or unavailable. Please try again in a moment."))
		return {"message": res["message"], "credits": 0, "credits_left": None}

	from neotec_saas.utils.hmac_auth import signed_call, site_secret

	tid = _tenant_id(tenant_id)
	if not (s.control_plane_url and tid):
		frappe.throw(_("This site is not linked to a control plane for AI"))
	return signed_call(
		s.control_plane_url,
		"neotec_saas.neotec_ai.gateway.complete",
		site_secret(),
		{
			"tenant_id": tid, "user": frappe.session.user, "feature": feature, "messages": messages, "tools": tools,
			"vision": vision, "max_tokens": max_tokens, "json_mode": json_mode,
		},
		timeout=(cint(s.ai_timeout) or 90) + 30,
	)


def language() -> str:
	pref = frappe.get_cached_doc("SaaS Settings").ai_language or "User language"
	if pref == "Arabic":
		return "ar"
	if pref == "English":
		return "en"
	return "ar" if (frappe.local.lang or "en").startswith("ar") else "en"
