import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate


class SaaSOffer(Document):
	def validate(self):
		if self.discount_type == "Percentage" and not (0 < (self.discount_value or 0) <= 100):
			frappe.throw(_("Percentage must be between 0 and 100"))
		if (self.discount_value or 0) <= 0:
			frappe.throw(_("Discount value must be greater than zero"))
		if self.valid_from and self.valid_till and getdate(self.valid_till) < getdate(self.valid_from):
			frappe.throw(_("Valid Till cannot be before Valid From"))
