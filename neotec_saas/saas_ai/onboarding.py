"""AI onboarding: from the business description given at signup, prepare starter item groups,
items and customer groups so the customer's ERP is not empty on day one. Never blocks setup."""

import frappe

from .client import chat
from .provider import parse_json

PROMPT = """A new company in Saudi Arabia is starting ERPNext. Business type: {btype}. Description: {desc}
Return ONLY JSON: {{"item_groups": [{{"en": str, "ar": str}}], "items": [{{"name_en": str, "name_ar": str, "group_en": str,
"uom": one of ["Nos","Unit","Box","Kg","Litre","Meter","Hour","Day","Month","Service"], "is_stock_item": bool, "rate": number}}],
"customer_groups": [{{"en": str, "ar": str}}]}}
At most 6 item groups, 15 items, 3 customer groups. Typical items for this business; rates are typical SAR prices before VAT."""


def _translation(src, ar):
	if ar and frappe.db.exists("DocType", "Translation") and not frappe.db.exists("Translation", {"source_text": src, "language": "ar"}):
		frappe.get_doc({"doctype": "Translation", "language": "ar", "source_text": src, "translated_text": ar}).insert(ignore_permissions=True)


def seed(payload: dict, tenant_id: str | None = None) -> dict:
	desc = (payload.get("business_description") or "").strip()
	if not desc:
		return {"skipped": "no description"}
	try:
		res = chat([{"role": "user", "content": PROMPT.format(btype=payload.get("business_type") or "General", desc=desc[:1000])}],
			feature="onboarding", max_tokens=2500, json_mode=True, tenant_id=tenant_id)
		data = parse_json((res.get("message") or {}).get("content") or "")
	except Exception:
		frappe.log_error(title="Neotec AI onboarding skipped")
		return {"skipped": "ai unavailable"}
	created = {"item_groups": 0, "items": 0, "customer_groups": 0}
	root_ig = frappe.db.get_value("Item Group", {"is_group": 1, "parent_item_group": ["in", ["", None]]}, "name") or "All Item Groups"
	for g in (data.get("item_groups") or [])[:6]:
		name = (g.get("en") or "").strip()[:100]
		if name and not frappe.db.exists("Item Group", name):
			frappe.get_doc({"doctype": "Item Group", "item_group_name": name, "parent_item_group": root_ig, "is_group": 0}).insert(ignore_permissions=True)
			created["item_groups"] += 1
		_translation(name, g.get("ar"))
	for it in (data.get("items") or [])[:15]:
		name = (it.get("name_en") or "").strip()[:140]
		if not name or frappe.db.exists("Item", {"item_name": name}):
			continue
		group = it.get("group_en") if frappe.db.exists("Item Group", it.get("group_en") or "") else root_ig
		uom = it.get("uom") if frappe.db.exists("UOM", it.get("uom") or "") else "Nos"
		item = frappe.get_doc({"doctype": "Item", "item_code": name, "item_name": name, "item_group": group, "stock_uom": uom,
			"is_stock_item": 1 if it.get("is_stock_item") else 0, "description": f"{name}\n{it.get('name_ar') or ''}".strip(),
			"standard_rate": it.get("rate") or 0})
		item.insert(ignore_permissions=True)
		_translation(name, it.get("name_ar"))
		created["items"] += 1
	root_cg = frappe.db.get_value("Customer Group", {"is_group": 1, "parent_customer_group": ["in", ["", None]]}, "name") or "All Customer Groups"
	for g in (data.get("customer_groups") or [])[:3]:
		name = (g.get("en") or "").strip()[:100]
		if name and not frappe.db.exists("Customer Group", name):
			frappe.get_doc({"doctype": "Customer Group", "customer_group_name": name, "parent_customer_group": root_cg}).insert(ignore_permissions=True)
			created["customer_groups"] += 1
		_translation(name, g.get("ar"))
	return created
