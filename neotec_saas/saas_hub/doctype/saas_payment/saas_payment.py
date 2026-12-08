import frappe
from frappe import _
from frappe.model.document import Document


class SaaSPayment(Document):
	def validate(self):
		if self.purpose == "Invoice" and not self.invoice:
			frappe.throw(_("Invoice is required"))


@frappe.whitelist()
def mark_received(payment: str):
	"""Back-office confirms a bank transfer."""
	frappe.only_for(("System Manager", "SaaS Admin"))
	from neotec_saas.saas_hub.billing.engine import apply_payment

	apply_payment(payment)
	return "Paid"


@frappe.whitelist()
def reverify(payment: str):
	frappe.only_for(("System Manager", "SaaS Admin"))
	from neotec_saas.saas_hub.billing.engine import verify_payment

	return verify_payment(payment)
