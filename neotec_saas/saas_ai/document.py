"""Document AI: read a supplier invoice (photo or PDF) into a draft Purchase Invoice, with KSA checks."""

import base64
import io
import json

import frappe
from frappe import _
from frappe.utils import flt, getdate

from neotec_saas.saas_fatoora.utils import is_valid_vat

from .client import chat
from .provider import parse_json

PROMPT = """Read this supplier tax invoice (Saudi Arabia; Arabic and/or English) and return ONLY a JSON object:
{"supplier_name": str, "supplier_name_ar": str|null, "supplier_vat": str|null, "supplier_cr": str|null,
 "invoice_number": str|null, "invoice_date": "YYYY-MM-DD"|null, "currency": "SAR",
 "lines": [{"description": str, "qty": number, "rate": number, "amount": number, "vat_rate": number}],
 "subtotal": number, "vat_amount": number, "total": number, "is_simplified": bool, "confidence": "high"|"medium"|"low"}
Rules: amounts exclude VAT unless the line clearly includes it; dates converted from Hijri to Gregorian if needed;
digits converted from Arabic-Indic to Western; null when not printed. No commentary."""

IMAGE_TYPES = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}


def _file_bytes(file_url: str):
	f = frappe.get_doc("File", {"file_url": file_url})
	if not frappe.has_permission("File", "read", doc=f):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	return (f.file_name or file_url).rsplit(".", 1)[-1].lower(), f.get_content()


def _pdf_text(content: bytes) -> str:
	from pypdf import PdfReader

	reader = PdfReader(io.BytesIO(content))
	return "\n".join((p.extract_text() or "") for p in reader.pages[:5]).strip()


def checks(data: dict) -> list:
	"""Pure validation of an extracted invoice; returns human-readable warnings."""
	w = []
	vat = (data.get("supplier_vat") or "").strip()
	if not vat:
		w.append("No supplier VAT number found - input VAT may not be recoverable.")
	elif not is_valid_vat(vat):
		w.append(f"Supplier VAT number {vat} is not a valid KSA VAT number (15 digits, starts and ends with 3).")
	lines = data.get("lines") or []
	line_total = round(sum(flt(l.get("amount")) or flt(l.get("qty")) * flt(l.get("rate")) for l in lines), 2)
	sub, tax, tot = flt(data.get("subtotal")), flt(data.get("vat_amount")), flt(data.get("total"))
	if lines and sub and abs(line_total - sub) > 0.05:
		w.append(f"Lines add up to {line_total:.2f} but the subtotal says {sub:.2f}.")
	if sub and tax and abs(tax - sub * 0.15) > max(0.05, sub * 0.002) and abs(tax) > 0:
		w.append(f"VAT {tax:.2f} is not 15% of {sub:.2f} - check for zero-rated or exempt lines.")
	if sub and tot and abs(sub + tax - tot) > 0.05:
		w.append(f"Subtotal + VAT ({sub + tax:.2f}) does not equal the total ({tot:.2f}).")
	if data.get("confidence") == "low":
		w.append("The scan was hard to read - check every value.")
	return w


def _match(data: dict):
	supplier = None
	if data.get("supplier_vat"):
		supplier = frappe.db.get_value("Supplier", {"tax_id": data["supplier_vat"]}, "name")
	if not supplier and data.get("supplier_name"):
		supplier = frappe.db.get_value("Supplier", {"supplier_name": ["like", f"%{data['supplier_name'][:40]}%"]}, "name")
	default_item = frappe.db.get_single_value("SaaS Settings", "ai_default_purchase_item")
	items = []
	for l in data.get("lines") or []:
		desc = (l.get("description") or "")[:140]
		code = frappe.db.get_value("Item", {"item_name": desc, "disabled": 0}, "name") or frappe.db.get_value(
			"Item", {"item_name": ["like", f"%{desc[:30]}%"], "disabled": 0, "is_purchase_item": 1}, "name") if desc else None
		items.append({"description": desc, "qty": flt(l.get("qty")) or 1, "rate": flt(l.get("rate")) or flt(l.get("amount")),
			"item_code": code or default_item, "matched": bool(code)})
	return supplier, items


@frappe.whitelist(methods=["POST"])
def scan_purchase_invoice(file_url: str):
	frappe.has_permission("Purchase Invoice", "create", throw=True)
	ext, content = _file_bytes(file_url)
	if ext in IMAGE_TYPES:
		url = f"data:{IMAGE_TYPES[ext]};base64,{base64.b64encode(content).decode()}"
		msgs = [{"role": "user", "content": [{"type": "text", "text": PROMPT}, {"type": "image_url", "image_url": {"url": url}}]}]
		res = chat(msgs, feature="scan_invoice", vision=True, max_tokens=2500, json_mode=True)
	elif ext == "pdf":
		text = _pdf_text(content)
		if len(text) < 40:
			frappe.throw(_("This PDF is a scanned image. Upload a photo or screenshot of the invoice (JPG/PNG) instead."))
		msgs = [{"role": "user", "content": PROMPT + "\n\nInvoice text:\n" + text[:15000]}]
		res = chat(msgs, feature="scan_invoice", max_tokens=2500, json_mode=True)
	else:
		frappe.throw(_("Upload a JPG, PNG, WEBP or PDF file"))
	try:
		data = parse_json((res.get("message") or {}).get("content") or "")
	except (ValueError, json.JSONDecodeError):
		frappe.throw(_("The AI could not read this invoice. Try a clearer image."))
	supplier, items = _match(data)
	frappe.get_doc({"doctype": "SaaS AI Log", "user": frappe.session.user, "feature": "scan_invoice", "credits": res.get("credits") or 0,
		"question": file_url, "answer": json.dumps(data, ensure_ascii=False)[:20000]}).insert(ignore_permissions=True)
	return {"data": data, "supplier": supplier, "items": items, "warnings": checks(data), "credits_left": res.get("credits_left")}


@frappe.whitelist(methods=["POST"])
def create_purchase_invoice(data: str | dict, supplier: str, company: str, items: str | list, file_url: str | None = None):
	data = json.loads(data) if isinstance(data, str) else data
	items = json.loads(items) if isinstance(items, str) else items
	frappe.has_permission("Purchase Invoice", "create", throw=True)
	if not supplier or not frappe.db.exists("Supplier", supplier):
		frappe.throw(_("Choose the supplier"))
	pi = frappe.new_doc("Purchase Invoice")
	pi.update({"company": company, "supplier": supplier, "bill_no": data.get("invoice_number"),
		"posting_date": frappe.utils.nowdate(), "set_posting_time": 0,
		"remarks": _("Created from a scanned invoice by Neotec AI. Check before submitting.")})
	if data.get("invoice_date"):
		try:
			pi.bill_date = getdate(data["invoice_date"])
		except Exception:
			pass
	for it in items or []:
		if not it.get("item_code"):
			frappe.throw(_("Choose an item for: {0}").format(it.get("description") or "?"))
		pi.append("items", {"item_code": it["item_code"], "description": it.get("description"), "qty": flt(it.get("qty")) or 1, "rate": flt(it.get("rate"))})
	if flt(data.get("vat_amount")):
		tpl = frappe.db.get_value("Purchase Taxes and Charges Template", {"company": company, "is_default": 1}, "name")
		if tpl:
			pi.taxes_and_charges = tpl
			try:
				from erpnext.controllers.accounts_controller import get_taxes_and_charges

				pi.set("taxes", get_taxes_and_charges("Purchase Taxes and Charges Template", tpl))
			except Exception:
				pass
	pi.insert()
	if file_url:
		frappe.get_doc({"doctype": "File", "file_url": file_url, "attached_to_doctype": "Purchase Invoice", "attached_to_name": pi.name,
			"is_private": 1}).insert(ignore_permissions=True)
	return {"name": pi.name, "grand_total": pi.grand_total, "expected_total": flt(data.get("total"))}
