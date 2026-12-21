import frappe
from frappe import _
from frappe.model.document import Document

from neotec_saas.saas_fatoora.utils import is_valid_vat


class FatooraDevice(Document):
	def validate(self):
		from neotec_saas.saas_fatoora.ksa_data import digits, normalize_number, party_id_error

		for f in ("vat_number", "building_no", "additional_no", "postal_code", "crn"):
			self.set(f, normalize_number(self.get(f)))
		if not is_valid_vat(self.vat_number):
			frappe.throw(_("VAT number must be exactly 15 digits (0-9), starting and ending with 3. It has {0} characters.").format(len(self.vat_number)))
		for f, n, label in (("building_no", 4, _("Building number")), ("additional_no", 4, _("Additional number")), ("postal_code", 5, _("Postal code"))):
			if not digits(self.get(f), n):
				frappe.throw(_("{0} must be exactly {1} digits (0-9). It has {2} characters.").format(label, n, len(self.get(f) or "")))
		err = party_id_error(self.crn_scheme or "CRN", self.crn)
		if err:
			frappe.throw(err)
		if not self.egs_serial:
			self.egs_serial = f"1-Neotec|2-Fatoora|3-{frappe.generate_hash(length=12)}"
		if self.is_default:
			others = frappe.get_all(
				"Fatoora Device",
				filters={"company": self.company, "is_default": 1, "name": ["!=", self.name or ""], "pos_profile": ["in", ["", None]]},
				pluck="name",
			)
			for o in others:
				frappe.db.set_value("Fatoora Device", o, "is_default", 0)
		self._check_shared_route()
		if not self.is_new():
			before = self.get_doc_before_save()
			locked = ("vat_number", "environment", "invoice_types")
			if before and before.status == "Active" and any(before.get(f) != self.get(f) for f in locked):
				frappe.throw(_("VAT number, environment and invoice types are locked after onboarding. Create a new device instead."))

	def _check_shared_route(self):
		"""Several devices may share a POS profile, branch or cost center when cashiers tell them apart."""
		mine = {r.user for r in (self.get("users") or [])}
		for field in ("pos_profile", "branch", "cost_center"):
			value = self.get(field)
			if not value:
				continue
			others = frappe.get_all("Fatoora Device", filters={"company": self.company, field: value, "name": ["!=", self.name or ""]}, pluck="name")
			if not others:
				continue
			theirs = {}
			for r in frappe.get_all("Fatoora Device User", filters={"parent": ["in", others], "parenttype": "Fatoora Device"}, fields=["parent", "user"]):
				theirs.setdefault(r.parent, set()).add(r.user)
			for o in others:
				clash = mine & theirs.get(o, set())
				if clash:
					frappe.throw(_("User {0} is already a cashier on device {1} for the same {2}").format(", ".join(sorted(clash)), o, _(self.meta.get_label(field))))
			if not mine and any(not theirs.get(o) for o in others):
				frappe.msgprint(_("Another device for the same {0} has no cashiers listed. List the cashiers on each device so every invoice goes to the right one.").format(
					_(self.meta.get_label(field))), indicator="orange", alert=True)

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
