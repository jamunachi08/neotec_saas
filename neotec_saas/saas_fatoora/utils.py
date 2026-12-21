import base64
import io

import frappe
from frappe import _
from frappe.utils.password import decrypt, encrypt


def enc(value: str) -> str:
	return encrypt(value) if value else ""


def dec(value: str) -> str:
	return decrypt(value) if value else ""


def pick_device(candidates: list, user: str | None) -> str | None:
	"""candidates: [{name, users: [user, ...]}] for one POS profile / branch / cost center.
	The device listing the invoice's user wins; otherwise one with no users; otherwise the oldest (pure)."""
	if user:
		for c in candidates:
			if user in (c.get("users") or []):
				return c["name"]
	for c in candidates:
		if not c.get("users"):
			return c["name"]
	return candidates[0]["name"] if candidates else None


def _candidates(company, field, value) -> list:
	names = frappe.get_all("Fatoora Device", filters={"company": company, field: value}, pluck="name", order_by="creation asc")
	if not names:
		return []
	users = {}
	if frappe.db.table_exists("Fatoora Device User"):
		for r in frappe.get_all("Fatoora Device User", filters={"parent": ["in", names], "parenttype": "Fatoora Device"}, fields=["parent", "user"]):
			users.setdefault(r.parent, []).append(r.user)
	return [{"name": n, "users": users.get(n, [])} for n in names]


def get_device(company: str, pos_profile: str | None = None, branch: str | None = None, cost_center: str | None = None, user: str | None = None):
	"""The Fatoora Device for an invoice: POS profile, then branch, then cost center, then the company default.
	With several devices on the same POS profile, branch or cost center, the one listing the invoice's
	user (cashier) is used; a device with no users catches everyone else."""
	if not company or not frappe.db.table_exists("Fatoora Device"):
		return None
	meta = frappe.get_meta("Fatoora Device")
	name = None
	for field, value in (("pos_profile", pos_profile), ("branch", branch), ("cost_center", cost_center)):
		if value and meta.has_field(field):
			name = pick_device(_candidates(company, field, value), user)
			if name:
				break
	if not name:
		generic = {"company": company, "is_default": 1, "pos_profile": ["in", ["", None]]}
		name = frappe.db.get_value("Fatoora Device", generic, "name") or frappe.db.get_value(
			"Fatoora Device", {"company": company}, "name", order_by="creation asc")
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
	v = vat or ""
	return len(v) == 15 and all(c in "0123456789" for c in v) and v[0] == "3" and v[-1] == "3"
