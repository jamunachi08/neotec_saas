"""Control-plane AI gateway: tenants call it with their HMAC secret; it checks the plan's
credits, calls the provider with the platform's key (customers never see it) and meters usage."""

import json
import math

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

from neotec_saas.utils.hmac_auth import verify_signed_request

from .provider import AIProviderError, chat


def _period():
	return now_datetime().strftime("%Y-%m")


def credit_status(tenant: str) -> dict:
	t = frappe.db.get_value("SaaS Tenant", tenant, ["plan", "ai_period", "ai_credits_used", "ai_extra_credits"], as_dict=True)
	if not t:
		return {"enabled": False, "left": 0}
	plan = frappe.db.get_value("SaaS Plan", t.plan, ["ai_enabled", "ai_credits_monthly"], as_dict=True) or {}
	used = cint(t.ai_credits_used) if t.ai_period == _period() else 0
	allowance = cint(plan.get("ai_credits_monthly")) if cint(plan.get("ai_enabled")) else 0
	return {
		"enabled": bool(cint(plan.get("ai_enabled"))),
		"allowance": allowance,
		"used": used,
		"extra": cint(t.ai_extra_credits),
		"left": max(allowance - used, 0) + cint(t.ai_extra_credits),
	}


def _credits_for(prompt_tokens, completion_tokens) -> int:
	s = frappe.get_cached_doc("SaaS Settings")
	c = prompt_tokens / 1000 * flt(s.ai_credits_per_1k_input or 1) + completion_tokens / 1000 * flt(s.ai_credits_per_1k_output or 4)
	return max(1, math.ceil(c))


def _charge(tenant: str, credits: int) -> int:
	"""Take credits from the monthly allowance first, then purchased credits. Row-locked."""
	row = frappe.db.get_value("SaaS Tenant", tenant, ["plan", "ai_period", "ai_credits_used", "ai_extra_credits"], as_dict=True, for_update=True)
	period = _period()
	used = cint(row.ai_credits_used) if row.ai_period == period else 0
	plan = frappe.db.get_value("SaaS Plan", row.plan, ["ai_enabled", "ai_credits_monthly"], as_dict=True) or {}
	allowance = cint(plan.get("ai_credits_monthly")) if cint(plan.get("ai_enabled")) else 0
	from_month = min(credits, max(allowance - used, 0))
	from_extra = min(credits - from_month, cint(row.ai_extra_credits))
	frappe.db.set_value(
		"SaaS Tenant", tenant,
		{"ai_period": period, "ai_credits_used": used + from_month, "ai_extra_credits": cint(row.ai_extra_credits) - from_extra},
		update_modified=False,
	)
	return from_extra


def provider_chat(messages, tools=None, vision=False, max_tokens=1500, json_mode=False) -> dict:
	s = frappe.get_single("SaaS Settings")
	key = s.get_password("ai_api_key", raise_exception=False)
	if not (s.ai_base_url and key):
		frappe.throw(_("The AI provider is not configured (SaaS Settings > AI)"))
	model = (s.ai_vision_model if vision else s.ai_chat_model) or s.ai_chat_model
	try:
		return chat(s.ai_base_url, key, model, messages, tools=tools, max_tokens=max_tokens,
			timeout=cint(s.ai_timeout) or 90, json_mode=json_mode)
	except AIProviderError as exc:
		frappe.log_error(title="Neotec AI provider error", message=str(exc))
		frappe.throw(_("The AI service is busy or unavailable. Please try again in a moment."))


@frappe.whitelist(allow_guest=True, methods=["POST"])
def complete():
	"""Signed by a tenant (dedicated: its own secret; shared pool: the pool secret + tenant_id)."""
	raw = json.loads(frappe.request.get_data(as_text=True) or "{}")
	tid = raw.get("tenant_id")
	t = frappe.db.get_value("SaaS Tenant", tid, ["name", "status", "tenancy_mode", "pool_site"], as_dict=True) if tid else None
	if not t:
		frappe.throw(_("Unknown tenant"), frappe.AuthenticationError)
	if t.tenancy_mode == "Shared Database":
		secret = frappe.get_doc("SaaS Pool Site", t.pool_site).get_password("api_secret")
	else:
		secret = frappe.get_doc("SaaS Tenant", t.name).get_password("tenant_secret", raise_exception=False)
	payload = verify_signed_request(secret=secret)
	if payload.get("tenant_id") != t.name:
		frappe.throw(_("Tenant mismatch"), frappe.AuthenticationError)
	if t.status != "Active":
		frappe.throw(_("AI is available while your subscription is active."))
	status = credit_status(t.name)
	if not status["enabled"]:
		frappe.throw(_("Your plan does not include Neotec AI. Upgrade to use it."))
	if status["left"] <= 0:
		frappe.throw(_("Your AI credits for this month are used up. Buy a credit pack from your account page."))

	res = provider_chat(
		payload.get("messages") or [], tools=payload.get("tools"), vision=bool(payload.get("vision")),
		max_tokens=min(cint(payload.get("max_tokens")) or 1500, 4000), json_mode=bool(payload.get("json_mode")),
	)
	credits = _credits_for(res["prompt_tokens"], res["completion_tokens"])
	from_extra = _charge(t.name, credits)
	frappe.get_doc(
		{
			"doctype": "SaaS AI Usage", "tenant": t.name, "user": (payload.get("user") or "")[:140],
			"feature": (payload.get("feature") or "chat")[:60], "model": res["model"], "prompt_tokens": res["prompt_tokens"],
			"completion_tokens": res["completion_tokens"], "credits": credits, "from_extra": from_extra,
		}
	).insert(ignore_permissions=True)
	frappe.db.commit()
	return {"message": res["message"], "credits": credits, "credits_left": credit_status(t.name)["left"]}
