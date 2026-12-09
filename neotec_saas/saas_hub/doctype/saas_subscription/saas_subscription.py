import frappe
from frappe.model.document import Document


class SaaSSubscription(Document):
	def validate(self):
		from neotec_saas.saas_hub.billing.engine import plan_price

		self.price = plan_price(self.plan, self.billing_cycle)
		if self.pending_plan == self.plan:
			self.pending_plan = None
		if self.status == "Cancelled" and not self.cancelled_on:
			self.cancelled_on = frappe.utils.nowdate()


@frappe.whitelist()
def grant_free_days(subscription: str, days: int, reason: str):
	frappe.only_for(("System Manager", "SaaS Admin"))
	from neotec_saas.saas_hub.billing.engine import extend_subscription

	sub = extend_subscription(frappe.get_doc("SaaS Subscription", subscription), days, reason or frappe.session.user)
	return {"trial_end": sub.trial_end, "current_period_end": sub.current_period_end}
