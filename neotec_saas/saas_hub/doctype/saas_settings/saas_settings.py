import frappe
from frappe import _
from frappe.model.document import Document


MANAGED = (
	"platform_role", "control_plane_url", "tenant_id", "tenant_secret", "claimed_on", "account_url", "tenant_status",
	"plan_name", "valid_until", "max_users", "max_companies", "max_storage_mb", "allowed_modules", "theme_primary", "theme_logo",
)


def _managed_by_control_plane(doc) -> bool:
	"""On a customer site, only Administrator (operator) or the signed control-plane channel may change plan fields."""
	before = doc.get_doc_before_save()
	role = (before.platform_role if before else None) or doc.platform_role
	if role not in ("Dedicated Tenant", "Shared Pool"):
		return False
	if frappe.session.user == "Administrator" or frappe.flags.nsaas_system or frappe.flags.in_install or frappe.flags.in_migrate:
		return False
	if role == "Shared Pool":
		from neotec_saas.saas_tenant.isolation import user_tenant

		return bool(user_tenant())  # platform staff on a pool may manage it; tenant users may not
	return True


class SaaSSettings(Document):
	def validate(self):
		if _managed_by_control_plane(self):
			before = self.get_doc_before_save()
			changed = [f for f in MANAGED if before and (before.get(f) or "") != (self.get(f) or "") and f != "tenant_secret"]
			if self.get("tenant_secret") and self.tenant_secret != "*" * len(self.tenant_secret or ""):
				changed.append("tenant_secret")
			if changed:
				frappe.throw(_("These settings are managed by your provider and cannot be changed here."), frappe.PermissionError)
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
			from neotec_saas.install import seed_access_profiles, seed_catalog, seed_control_plane

			seed_control_plane()
			seed_catalog()
			seed_access_profiles()
		frappe.cache.delete_value("nsaas_user_tenant")
		if changed:
			# /saas, /signup and /cloud answer differently per role: drop any page or 404 Frappe cached
			from frappe.website.utils import clear_website_cache

			clear_website_cache()


@frappe.whitelist()
def generate_secret():
	if frappe.session.user != "Administrator" and frappe.get_cached_doc("SaaS Settings").platform_role == "Dedicated Tenant":
		frappe.throw(_("Only the site Administrator can do this"), frappe.PermissionError)
	frappe.only_for("System Manager")
	doc = frappe.get_single("SaaS Settings")
	secret = frappe.generate_hash(length=48)
	doc.tenant_secret = secret
	doc.save()
	return secret
