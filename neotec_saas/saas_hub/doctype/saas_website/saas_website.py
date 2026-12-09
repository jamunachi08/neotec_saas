import re

import frappe
from frappe import _
from frappe.model.document import Document

HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
COLOURS = ("primary_color", "accent_color", "background_color", "text_color", "card_color")


class SaaSWebsite(Document):
	def validate(self):
		for f in COLOURS:
			if self.get(f) and not HEX.match(self.get(f)):
				frappe.throw(_("{0} must be a colour like #0f766e").format(_(self.meta.get_label(f))))
		self.radius = max(0, min(int(self.radius or 0), 32))
		if self.custom_css and "</style" in self.custom_css.lower():
			frappe.throw(_("Custom CSS cannot contain a closing style tag"))

	def on_update(self):
		frappe.clear_cache()  # portal pages are cached per language
		before = self.get_doc_before_save()
		theme_changed = not before or any(before.get(f) != self.get(f) for f in ("primary_color", "logo", "apply_to_tenants"))
		if theme_changed and self.apply_to_tenants and frappe.db.get_single_value("SaaS Settings", "platform_role") == "Control Plane":
			from neotec_saas.saas_hub.provisioning import push_theme_to_all

			push_theme_to_all()
