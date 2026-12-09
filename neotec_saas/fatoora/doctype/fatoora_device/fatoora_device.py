import frappe
from frappe import _
from frappe.model.document import Document

from neotec_saas.fatoora.utils import is_valid_vat


class FatooraDevice(Document):
	def validate(self):
		self.vat_number = (self.vat_number or "").strip()
		if not is_valid_vat(self.vat_number):
			frappe.throw(_("VAT number must be 15 digits, starting and ending with 3."))
		if self.building_no and not (len(self.building_no) == 4 and self.building_no.isdigit()):
			frappe.throw(_("Building number must be exactly 4 digits."))
		if self.postal_code and not (len(self.postal_code) == 5 and self.postal_code.isdigit()):
			frappe.throw(_("Postal code must be exactly 5 digits."))
		if not self.egs_serial:
			self.egs_serial = f"1-Neotec|2-SaaSHub|3-{frappe.generate_hash(length=12)}"
		if self.is_default:
			others = frappe.get_all(
				"Fatoora Device",
				filters={"company": self.company, "is_default": 1, "name": ["!=", self.name or ""], "pos_profile": ["in", ["", None]]},
				pluck="name",
			)
			for o in others:
				frappe.db.set_value("Fatoora Device", o, "is_default", 0)
		if not self.is_new():
			before = self.get_doc_before_save()
			locked = ("vat_number", "environment", "invoice_types")
			if before and before.status == "Active" and any(before.get(f) != self.get(f) for f in locked):
				frappe.throw(_("VAT number, environment and invoice types are locked after onboarding. Create a new device instead."))

	def on_trash(self):
		if self.status == "Active" and frappe.db.exists("Fatoora Invoice", {"device": self.name}):
			frappe.throw(_("This device has signed invoices and cannot be deleted."))


@frappe.whitelist()
def prefill_from_company(company: str) -> dict:
	"""Best-effort defaults for a new device from Company + its primary Address."""
	c = frappe.get_cached_doc("Company", company)
	out = {"seller_name": c.company_name, "seller_name_ar": c.get("company_name_ar"), "vat_number": c.get("tax_id"),
		"crn": c.get("cr_number"), "cr_expiry": c.get("cr_expiry")}
	addr = frappe.db.get_value(
		"Dynamic Link", {"link_doctype": "Company", "link_name": company, "parenttype": "Address"}, "parent"
	)
	if addr:
		a = frappe.get_cached_doc("Address", addr)
		out.update(
			street=a.address_line1,
			district=a.get("fatoora_district") or a.address_line2,
			building_no=a.get("fatoora_building_no"),
			city=a.city,
			postal_code=a.pincode,
		)
	return out
