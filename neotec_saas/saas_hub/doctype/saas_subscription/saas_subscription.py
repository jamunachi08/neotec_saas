import frappe
from frappe import _
from frappe.model.document import Document


class SaaSSubscription(Document):
	def validate(self):
		from neotec_saas.saas_hub.billing.engine import plan_price

		self.price = plan_price(self.plan, self.billing_cycle)
		if self.pending_plan == self.plan:
			self.pending_plan = None
		if self.status == "Cancelled" and not self.cancelled_on:
			self.cancelled_on = frappe.utils.nowdate()
