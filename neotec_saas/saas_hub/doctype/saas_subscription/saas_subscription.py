import frappe
from frappe.model.document import Document

PUSH_FIELDS = ("extra_users", "plan", "status")


class SaaSSubscription(Document):
	def validate(self):
		from neotec_saas.saas_hub.billing.engine import plan_price
		from neotec_saas.saas_hub.catalog import refresh_prices

		self.price = plan_price(self.plan, self.billing_cycle)
		if self.pending_plan == self.plan:
			self.pending_plan = None
		if self.status == "Cancelled" and not self.cancelled_on:
			self.cancelled_on = frappe.utils.nowdate()
		refresh_prices(self)

	def on_update(self):
		"""Seats or modules changed (customer purchase or admin edit): push to the customer's ERP."""
		if self.flags.nsaas_no_push or not self.tenant:
			return
		before = self.get_doc_before_save()
		if not before:
			return
		mods = lambda d: sorted((r.app_module, r.source, r.status, str(r.trial_end or "")) for r in d.get("app_modules") or [])
		if any(before.get(f) != self.get(f) for f in PUSH_FIELDS) or mods(before) != mods(self):
			if frappe.db.get_value("SaaS Tenant", self.tenant, "status") in ("Active", "Suspended"):
				frappe.enqueue("neotec_saas.saas_hub.provisioning.push_plan", tenant=self.tenant, enqueue_after_commit=True)


@frappe.whitelist()
def grant_free_days(subscription: str, days: int, reason: str):
	frappe.only_for(("System Manager", "SaaS Admin"))
	from neotec_saas.saas_hub.billing.engine import extend_subscription

	sub = extend_subscription(frappe.get_doc("SaaS Subscription", subscription), days, reason or frappe.session.user)
	return {"trial_end": sub.trial_end, "current_period_end": sub.current_period_end}


@frappe.whitelist()
def grant(subscription: str, users: int = 0, modules: str | None = None, reason: str | None = None):
	"""Back office: give users / modules free of charge (shown as Granted)."""
	frappe.only_for(("System Manager", "SaaS Admin"))
	import json

	from frappe.utils import cint, nowdate

	sub = frappe.get_doc("SaaS Subscription", subscription)
	sub.extra_users = cint(sub.extra_users) + max(cint(users), 0)
	have = {r.app_module for r in sub.app_modules}
	for k in json.loads(modules) if modules else []:
		if k not in have:
			sub.append("app_modules", {"app_module": k, "source": "Granted", "status": "Active", "added_on": nowdate()})
	sub.save()
	sub.add_comment("Info", frappe._("Granted {0} users and modules {1}: {2}").format(cint(users), modules or "-", reason or ""))
	return {"total_users": sub.total_users}
