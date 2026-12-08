import frappe
from frappe import _
from frappe.model.document import Document


class SaaSSettings(Document):
	def validate(self):
		for f in ("portal_base_url", "control_plane_url", "fc_base_url"):
			if self.get(f):
				self.set(f, self.get(f).strip().rstrip("/"))

	def on_update(self):
		before = self.get_doc_before_save()
		changed = not before or before.platform_role != self.platform_role
		if self.platform_role == "Shared Pool":
			from neotec_saas.saas_tenant.isolation import ensure_isolation_fields

			ensure_isolation_fields()
		if self.platform_role == "Control Plane" and changed:
			from neotec_saas.install import seed_control_plane

			seed_control_plane()
		frappe.cache.delete_value("nsaas_user_tenant")


@frappe.whitelist()
def generate_secret():
	frappe.only_for("System Manager")
	doc = frappe.get_single("SaaS Settings")
	secret = frappe.generate_hash(length=48)
	doc.tenant_secret = secret
	doc.save()
	return secret
