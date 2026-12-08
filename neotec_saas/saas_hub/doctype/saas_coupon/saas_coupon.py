import frappe
from frappe import _
from frappe.model.document import Document


class SaaSCoupon(Document):
	def autoname(self):
		self.code = (self.code or "").strip().upper()
		self.name = self.code

	def validate(self):
		if self.discount_type == "Percentage" and not (0 < (self.discount_value or 0) <= 100):
			frappe.throw(_("Percentage must be between 0 and 100"))
