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
