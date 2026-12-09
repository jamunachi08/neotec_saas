"""One-click AI actions on any form: summarise, write item descriptions, draft emails, next step, translate."""

import json

import frappe
from frappe import _

from .client import chat, is_enabled, language
from .tools import get_record

ACTIONS = {
	"summarize": {"label": "Summarise this record", "label_ar": "لخّص هذا السجل", "doctypes": "*"},
	"describe_item": {"label": "Write a product description (EN + AR)", "label_ar": "اكتب وصفاً للصنف (عربي وإنجليزي)", "doctypes": ["Item"]},
	"email_customer": {"label": "Draft an email to the customer", "label_ar": "اكتب بريداً للعميل",
		"doctypes": ["Quotation", "Sales Order", "Sales Invoice", "Delivery Note"]},
	"email_supplier": {"label": "Draft an email to the supplier", "label_ar": "اكتب بريداً للمورد",
		"doctypes": ["Purchase Order", "Request for Quotation", "Purchase Invoice"]},
	"next_step": {"label": "Suggest the next step", "label_ar": "اقترح الخطوة التالية",
		"doctypes": ["Lead", "Opportunity", "Customer", "Quotation", "Issue", "Project", "Task"]},
	"collection_message": {"label": "Polite payment reminder", "label_ar": "تذكير مهذب بالسداد", "doctypes": ["Sales Invoice"]},
}

PROMPTS = {
	"summarize": "Summarise this {doctype} for a busy manager in 3-6 bullet points: who, what, amounts, dates, status, anything unusual.",
	"describe_item": "Write a selling description for this product: first an English paragraph (40-70 words), then an Arabic paragraph of the same meaning. Plain text, no headings, no prices.",
	"email_customer": "Draft a short, professional email to the customer about this {doctype}: greeting, the key facts (number, amount with VAT, dates), what happens next, polite close. Subject line first.",
	"email_supplier": "Draft a short, professional email to the supplier about this {doctype}: the key facts, what we need from them, polite close. Subject line first.",
	"next_step": "Based on this {doctype}, suggest the single best next action and why, then two alternatives. Be specific and short.",
	"collection_message": "Write a polite, firm WhatsApp-length payment reminder for this unpaid invoice: invoice number, amount due, due date, how to pay. No threats.",
}


@frappe.whitelist()
def available(doctype: str):
	if not is_enabled():
		return []
	lang = language()
	return [{"action": k, "label": v["label_ar"] if lang == "ar" else v["label"]} for k, v in ACTIONS.items()
		if v["doctypes"] == "*" or doctype in v["doctypes"]]


@frappe.whitelist(methods=["POST"])
def run(action: str, doctype: str, name: str):
	if action not in ACTIONS:
		frappe.throw(_("Unknown AI action"))
	spec = ACTIONS[action]
	if spec["doctypes"] != "*" and doctype not in spec["doctypes"]:
		frappe.throw(_("This action is not available here"))
	record = get_record(doctype, name)  # permission-checked, secrets removed
	lang = language()
	instruction = PROMPTS[action].format(doctype=doctype)
	if action != "describe_item":
		instruction += " Write in Arabic." if lang == "ar" else " Write in English."
	msgs = [
		{"role": "system", "content": "You are a careful business writer for a company in Saudi Arabia. Use only the facts in the record. Amounts in SAR."},
		{"role": "user", "content": instruction + "\n\nRecord:\n" + json.dumps(record, ensure_ascii=False, default=str)[:10000]},
	]
	res = chat(msgs, feature=f"action:{action}", max_tokens=900)
	text = ((res.get("message") or {}).get("content") or "").strip()
	frappe.get_doc({"doctype": "Neotec AI Log", "user": frappe.session.user, "feature": f"action:{action}", "credits": res.get("credits") or 0,
		"reference_doctype": doctype, "reference_name": name, "question": spec["label"], "answer": text[:20000]}).insert(ignore_permissions=True)
	return {"text": text, "target_field": "description" if action == "describe_item" else None, "credits_left": res.get("credits_left")}
