import re

import frappe
from frappe import _
from frappe.model.document import Document

SUBDOMAIN_RE = re.compile(r"^[a-z][a-z0-9-]{2,30}[a-z0-9]$")


def validate_subdomain(sub: str):
	sub = (sub or "").strip().lower()
	if not SUBDOMAIN_RE.match(sub) or "--" in sub:
		frappe.throw(_("Subdomain must be 4-32 characters: lowercase letters, digits and hyphens, starting with a letter."))
	reserved = (frappe.db.get_single_value("SaaS Settings", "reserved_subdomains") or "").replace(" ", "").split(",")
	if sub in reserved:
		frappe.throw(_("This subdomain is reserved"))
	return sub


def make_abbr(name: str) -> str:
	words = [w for w in re.split(r"[^A-Za-z0-9]+", name or "") if w]
	abbr = "".join(w[0] for w in words[:4]).upper() or "CO"
	return abbr[:5]


class SaaSTenant(Document):
	def validate(self):
		self.subdomain = validate_subdomain(self.subdomain)
		if not self.company_abbr:
			self.company_abbr = make_abbr(self.company_name)
		if self.tenancy_mode == "Shared Database":
			self.provisioner = "Shared Pool"
		elif not self.provisioner or self.provisioner == "Shared Pool":
			self.provisioner = frappe.db.get_single_value("SaaS Settings", "dedicated_provisioner") or "Frappe Cloud"


@frappe.whitelist()
def open_as_admin(tenant: str) -> str:
	"""Back-office SSO into the tenant as its admin user (audited by Version/Activity log)."""
	frappe.only_for(("System Manager", "SaaS Admin"))
	from neotec_saas.saas_hub.api.account import sso_url

	t = frappe.get_doc("SaaS Tenant", tenant)
	frappe.get_doc(
		{"doctype": "Comment", "comment_type": "Info", "reference_doctype": "SaaS Tenant", "reference_name": tenant,
		 "content": _("{0} opened the tenant ERP via support login").format(frappe.session.user)}
	).insert(ignore_permissions=True)
	return sso_url(t, t.admin_email)
