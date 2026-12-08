import base64
import io

import frappe
from frappe import _
from frappe.utils.password import decrypt, encrypt


def enc(value: str) -> str:
	return encrypt(value) if value else ""


def dec(value: str) -> str:
	return decrypt(value) if value else ""


def get_device(company: str, pos_profile: str | None = None):
	"""Return the Fatoora Device doc for a company (POS profile specific first)."""
	if not company or not frappe.db.table_exists("Fatoora Device"):
		return None
	name = None
	if pos_profile:
		name = frappe.db.get_value("Fatoora Device", {"company": company, "pos_profile": pos_profile}, "name")
	if not name:
		name = frappe.db.get_value(
			"Fatoora Device",
			{"company": company, "is_default": 1, "pos_profile": ["in", ["", None]]},
			"name",
		) or frappe.db.get_value("Fatoora Device", {"company": company}, "name", order_by="creation asc")
	return frappe.get_doc("Fatoora Device", name) if name else None


def device_credentials(device) -> tuple:
	"""(binary_security_token, secret, private_key_pem) for the active stage of a device."""
	key = dec(device.private_key_enc)
	if device.status == "Active" and device.production_token:
		return device.production_token, dec(device.production_secret_enc), key
	return device.compliance_token, dec(device.compliance_secret_enc), key


@frappe.whitelist()
def qr_image(qr_b64: str | None = None, scale: int = 3) -> str:
	"""Return a data: URI PNG for a TLV base64 QR string (usable in print formats)."""
	if not qr_b64:
		return ""
	png = None
	try:
		import pyqrcode

		buf = io.BytesIO()
		pyqrcode.create(qr_b64, error="M").png(buf, scale=int(scale))
		png = buf.getvalue()
	except Exception:
		try:
			import qrcode

			img = qrcode.make(qr_b64)
			buf = io.BytesIO()
			img.save(buf, format="PNG")
			png = buf.getvalue()
		except Exception:
			frappe.log_error(title=_("Fatoora QR image generation failed"))
			return ""
	return "data:image/png;base64," + base64.b64encode(png).decode()


def invoice_qr_image(doc) -> str:
	"""Jinja helper: QR image for an invoice doc (Phase 1 or Phase 2)."""
	return qr_image(doc.get("fatoora_qr"))


def is_valid_vat(vat: str) -> bool:
	return bool(vat) and len(vat) == 15 and vat.isdigit() and vat[0] == "3" and vat[-1] == "3"
