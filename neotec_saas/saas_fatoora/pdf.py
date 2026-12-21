"""PDF/A-3 invoice with the ZATCA XML embedded (cleared XML for B2B, signed XML otherwise)."""

import frappe
from frappe import _

from .zatca.pdfa3 import embed_xml


def build(doctype: str, name: str) -> bytes:
	doc = frappe.get_doc(doctype, name)
	if not doc.get("fatoora_invoice"):
		frappe.throw(_("No ZATCA record for this invoice"))
	fi = frappe.get_doc("Fatoora Invoice", doc.fatoora_invoice)
	from .xml_store import any_xml

	xml = (any_xml(fi) or "").encode("utf-8")
	if not xml:
		frappe.throw(_("This invoice has no ZATCA XML yet"))
	fmt = {"Sales Invoice": "Fatoora Tax Invoice", "Purchase Invoice": "Fatoora Self-Billed Invoice"}.get(doctype)
	if fmt and not frappe.db.exists("Print Format", fmt):
		fmt = None
	pdf = frappe.get_print(doctype, name, print_format=fmt, as_pdf=True)
	title = f"{_('Tax Invoice')} {name}"
	return embed_xml(pdf, xml, f"{name}.xml", title)


def attach(doctype: str, name: str):
	"""Background: save the PDF/A-3 as a private attachment on the invoice."""
	try:
		content = build(doctype, name)
		fname = f"{name}-zatca.pdf"
		old = frappe.get_all("File", filters={"attached_to_doctype": doctype, "attached_to_name": name, "file_name": fname}, pluck="name")
		for f in old:
			frappe.delete_doc("File", f, ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "File",
				"file_name": fname,
				"attached_to_doctype": doctype,
				"attached_to_name": name,
				"is_private": 1,
				"content": content,
			}
		).insert(ignore_permissions=True)
	except Exception:
		frappe.log_error(title=f"PDF/A-3 generation failed for {name}")


@frappe.whitelist()
def download(doctype: str, name: str):
	frappe.has_permission(doctype, "read", name, throw=True)
	frappe.local.response.filename = f"{name}-zatca.pdf"
	frappe.local.response.filecontent = build(doctype, name)
	frappe.local.response.type = "download"
