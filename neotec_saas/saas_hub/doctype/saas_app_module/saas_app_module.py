import re

import frappe
from frappe import _
from frappe.model.document import Document


def _is_control_plane():
	return frappe.db.get_single_value("SaaS Settings", "platform_role") == "Control Plane"


class SaaSAppModule(Document):
	def validate(self):
		self.module_key = (self.module_key or "").strip().lower()
		if not re.fullmatch(r"[a-z][a-z0-9_]{1,39}", self.module_key):
			frappe.throw(_("Module Key: lowercase letters, digits and _ only"))
		deps = [d.app_module for d in self.get("depends_on") or []]
		if self.name in deps or self.module_key in deps:
			frappe.throw(_("A module cannot depend on itself"))
		# cycle check through the stored graph
		seen, stack = set(), list(deps)
		while stack:
			k = stack.pop()
			if k in (self.name, self.module_key):
				frappe.throw(_("Circular dependency between modules"))
			if k in seen:
				continue
			seen.add(k)
			stack.extend(frappe.get_all("SaaS App Module Link", filters={"parent": k, "parenttype": "SaaS App Module"}, pluck="app_module"))
		if self.is_core and (self.addon_monthly_price or self.addon_yearly_price):
			frappe.throw(_("Core modules are always included and cannot have an add-on price"))

	def on_update(self):
		if _is_control_plane():
			from neotec_saas.saas_hub.catalog import push_all

			push_all()
