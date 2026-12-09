"""Neotec AI Copilot: an agent loop over the tools in tools.py, with an audit log."""

import json

import frappe
from frappe import _
from frappe.utils import cint, nowdate

from . import tools as T
from .client import chat, is_enabled, language

MAX_STEPS = 6


def _agents_for_user():
	roles = set(frappe.get_roles())
	out = []
	for a in frappe.get_all("Neotec AI Agent", filters={"enabled": 1}, fields=["name", "agent_name", "agent_name_ar", "icon", "description",
			"description_ar", "is_default", "starter_prompts", "starter_prompts_ar"], order_by="is_default desc, agent_name asc"):
		need = frappe.get_all("Neotec AI Agent Role", filters={"parent": a.name, "parenttype": "Neotec AI Agent"}, pluck="role")
		if need and not (roles & set(need)) and "System Manager" not in roles:
			continue
		out.append(a)
	return out


@frappe.whitelist()
def agents():
	if not is_enabled():
		return {"enabled": False, "agents": []}
	lang = language()
	res = []
	for a in _agents_for_user():
		prompts = (a.starter_prompts_ar if lang == "ar" and a.starter_prompts_ar else a.starter_prompts) or ""
		res.append({
			"name": a.name, "icon": a.icon or "✨", "default": a.is_default,
			"label": (a.agent_name_ar if lang == "ar" and a.agent_name_ar else a.agent_name),
			"description": (a.description_ar if lang == "ar" and a.description_ar else a.description) or "",
			"prompts": [p.strip() for p in prompts.splitlines() if p.strip()][:6],
		})
	return {"enabled": True, "agents": res, "language": lang}


def _system_prompt(agent, lang, context_doctype=None, context_name=None):
	company = frappe.defaults.get_user_default("company") or frappe.db.get_single_value("Global Defaults", "default_company")
	lines = [
		f"You are {agent.agent_name}, an assistant inside ERPNext for {company or 'this company'} in Saudi Arabia. Today is {nowdate()}.",
		"Answer in Arabic." if lang == "ar" else "Answer in English.",
		"Rules: use the tools for any number or record - never invent data. Amounts are SAR with 2 decimals unless the record says otherwise.",
		"You can only read data the user is allowed to see. If a tool returns an error, explain it simply.",
		"To create anything, call propose_draft and tell the user to click 'Create draft' - nothing is saved without their click. Never claim you saved, submitted, paid or sent anything.",
		"Keep answers short: a one-line answer first, then up to 6 bullet points. Mention record names so the user can open them.",
		"VAT in KSA is 15%. ZATCA Phase 2: B2B (standard) invoices must be cleared before sharing; B2C (simplified) must be reported within 24 hours.",
	]
	if context_doctype and context_name:
		lines.append(f"The user is looking at {context_doctype} {context_name}. Use get_record on it when the question refers to 'this'.")
	if agent.instructions:
		lines.append("Company instructions for you: " + agent.instructions)
	return "\n".join(lines)


@frappe.whitelist(methods=["POST"])
def ask(question: str, agent: str | None = None, history: str | list | None = None,
		context_doctype: str | None = None, context_name: str | None = None):
	if not is_enabled():
		frappe.throw(_("Neotec AI is not enabled on this site"))
	question = (question or "").strip()[:4000]
	if not question:
		frappe.throw(_("Ask a question"))
	allowed = {a.name for a in _agents_for_user()}
	if not allowed:
		frappe.throw(_("No AI assistant is available for your role"))
	agent = agent if agent in allowed else frappe.db.get_value("Neotec AI Agent", {"is_default": 1, "enabled": 1}, "name")
	agent = agent if agent in allowed else sorted(allowed)[0]
	adoc = frappe.get_cached_doc("Neotec AI Agent", agent)
	enabled_tools = [t.strip() for t in (adoc.tools or "").splitlines() if t.strip() in T.SCHEMAS]
	schemas = [T.SCHEMAS[t] for t in enabled_tools]
	lang = language()

	if isinstance(history, str):
		try:
			history = json.loads(history)
		except ValueError:
			history = []
	msgs = [{"role": "system", "content": _system_prompt(adoc, lang, context_doctype, context_name)}]
	for h in (history or [])[-10:]:
		if isinstance(h, dict) and h.get("role") in ("user", "assistant") and isinstance(h.get("content"), str):
			msgs.append({"role": h["role"], "content": h["content"][:4000]})
	msgs.append({"role": "user", "content": question})

	credits, credits_left, audit, proposals, links = 0, None, [], [], []
	answer = ""
	for _step in range(MAX_STEPS):
		res = chat(msgs, tools=schemas or None, feature=f"copilot:{agent}", max_tokens=1500)
		credits += cint(res.get("credits"))
		credits_left = res.get("credits_left", credits_left)
		m = res.get("message") or {}
		calls = m.get("tool_calls") or []
		if not calls:
			answer = (m.get("content") or "").strip()
			break
		msgs.append({"role": "assistant", "content": m.get("content") or "", "tool_calls": calls})
		for c in calls:
			fn = (c.get("function") or {})
			name = fn.get("name")
			try:
				args = json.loads(fn.get("arguments") or "{}")
			except ValueError:
				args = {}
			result = T.run(name, args, adoc) if name in enabled_tools else {"error": "Tool not enabled for this assistant"}
			if name == "propose_draft" and isinstance(result, dict) and result.get("proposal_id"):
				proposals.append({"id": result["proposal_id"], "doctype": result["doctype"], "summary": result["summary"], "lines": result.get("lines", 0)})
			if name == "open_view" and isinstance(result, dict) and result.get("route"):
				links.append(result["route"])
			audit.append({"tool": name, "args": args, "ok": not (isinstance(result, dict) and result.get("error"))})
			msgs.append({"role": "tool", "tool_call_id": c.get("id"), "content": json.dumps(result, ensure_ascii=False, default=str)[:12000]})
	else:
		answer = _("I could not finish this within the step limit. Try a narrower question.")

	frappe.get_doc({
		"doctype": "Neotec AI Log", "user": frappe.session.user, "agent": agent, "feature": "copilot", "credits": credits,
		"reference_doctype": context_doctype if context_doctype and frappe.db.exists("DocType", context_doctype) else None,
		"reference_name": context_name if context_doctype else None,
		"question": question, "answer": answer[:20000], "tool_calls": json.dumps(audit, ensure_ascii=False, default=str)[:60000],
	}).insert(ignore_permissions=True)
	return {"answer": answer, "proposals": proposals, "links": links, "credits": credits, "credits_left": credits_left, "agent": agent}
