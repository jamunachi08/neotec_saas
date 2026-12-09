"""Daily AI business digest emailed to managers (opt-in: SaaS Settings > AI > daily digest)."""

import json

import frappe
from frappe import _

from .client import chat, is_enabled, language
from .tools import business_snapshot


def send_daily():
	s = frappe.get_cached_doc("SaaS Settings")
	if not is_enabled() or not s.ai_daily_digest or s.platform_role == "Shared Pool":
		return
	recipients = sorted({
		r.parent for r in frappe.get_all("Has Role", filters={"role": ["in", ["System Manager", "Accounts Manager"]], "parenttype": "User"}, fields=["parent"])
		if r.parent not in ("Administrator", "Guest") and frappe.db.get_value("User", r.parent, ["enabled", "user_type"]) == (1, "System User")
	})
	if not recipients:
		return
	frappe.set_user("Administrator")
	lang = language()
	for company in frappe.get_all("Company", pluck="name"):
		try:
			snap = {"yesterday": business_snapshot("yesterday", company), "month_to_date": business_snapshot("this_month", company)}
			res = chat(
				[{"role": "system", "content": "You write a 5-bullet morning brief for a business owner in Saudi Arabia. Facts only from the data. Flag risks (overdue receivables, ZATCA issues) first."},
				 {"role": "user", "content": ("Write in Arabic. " if lang == "ar" else "Write in English. ") + json.dumps(snap, ensure_ascii=False, default=str)}],
				feature="daily_digest", max_tokens=600,
			)
			text = ((res.get("message") or {}).get("content") or "").strip()
			html = "<br>".join(frappe.utils.escape_html(text).splitlines())
			frappe.sendmail(recipients=recipients, subject=_("Your morning brief - {0}").format(company), message=f"<div dir='{'rtl' if lang == 'ar' else 'ltr'}'>{html}</div>")
		except Exception:
			frappe.log_error(title=f"AI digest failed for {company}")
