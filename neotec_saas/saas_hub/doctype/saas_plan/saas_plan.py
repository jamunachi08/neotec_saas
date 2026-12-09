import frappe
from frappe import _
from frappe.model.document import Document


class SaaSPlan(Document):
	def validate(self):
		if not self.is_free and not (self.monthly_price or self.yearly_price):
			frappe.throw(_("Set a monthly or yearly price, or tick Free Plan"))
		apps = [a.strip() for a in (self.apps or "").split(",") if a.strip()]
		for required in ("erpnext", "neotec_saas"):
			if required not in apps:
				apps.append(required)
		self.apps = ",".join(apps)

	def on_update(self):
		"""Included users or modules changed: re-push customers on this plan."""
		if frappe.db.get_single_value("SaaS Settings", "platform_role") != "Control Plane":
			return
		before = self.get_doc_before_save()
		keys = ("max_users", "free_viewer_users", "extra_user_monthly_price", "ai_enabled")
		inc = lambda d: sorted(r.app_module for r in d.get("included_app_modules") or [])
		if before and (any(before.get(k) != self.get(k) for k in keys) or inc(before) != inc(self)):
			for name in frappe.get_all("SaaS Tenant", filters={"plan": self.name, "status": "Active"}, pluck="name"):
				frappe.enqueue("neotec_saas.saas_hub.provisioning.push_plan", tenant=name, enqueue_after_commit=True)
