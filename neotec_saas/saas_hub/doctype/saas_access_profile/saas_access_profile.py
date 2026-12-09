import re

import frappe
from frappe import _
from frappe.model.document import Document

FORBIDDEN_ROLES = {"Administrator", "Guest", "All", "Desk User"}


class SaaSAccessProfile(Document):
	def validate(self):
		self.profile_key = (self.profile_key or "").strip().lower()
		if not re.fullmatch(r"[a-z][a-z0-9_]{1,39}", self.profile_key):
			frappe.throw(_("Profile Key: lowercase letters, digits and _ only"))
		seen = set()
		for r in list(self.roles or []):
			r.role = (r.role or "").strip()
			if r.role in FORBIDDEN_ROLES:
				frappe.throw(_("Role {0} cannot be used in an access profile").format(r.role))
			if r.role in seen:
				self.remove(r)
			seen.add(r.role)
		if not self.roles:
			frappe.throw(_("Add at least one role"))
		role = frappe.db.get_single_value("SaaS Settings", "platform_role")
		if role in ("Dedicated Tenant", "Shared Pool") and not frappe.flags.nsaas_system:
			if self.managed:
				frappe.throw(_("This profile is managed by your provider and cannot be changed here."), frappe.PermissionError)
			from neotec_saas.saas_tenant.team import allowed_roles

			bad = [r.role for r in self.roles if r.role not in allowed_roles()]
			if bad:
				frappe.throw(_("These roles are not available on your plan: {0}").format(", ".join(bad)))

	def on_trash(self):
		if self.managed and not frappe.flags.nsaas_system:
			frappe.throw(_("This profile is managed by your provider and cannot be deleted."), frappe.PermissionError)
		if frappe.db.exists("SaaS Team Member Profile", {"profile": self.name}):
			frappe.throw(_("Remove this profile from your users first"))

	def on_update(self):
		if frappe.db.get_single_value("SaaS Settings", "platform_role") == "Control Plane" and not self.managed:
			from neotec_saas.saas_hub.catalog import push_all

			push_all()
