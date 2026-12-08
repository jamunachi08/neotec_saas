"""Row-level tenant isolation for Shared Pool sites.

Model:
  * Each tenant = one Company + its users. Transactions are isolated with a
    User Permission on Company (apply to all doctypes).
  * Masters that have no Company link (Customer, Item, ...) carry a custom
    field `nsaas_tenant`. Rows with an empty value are shared seed data
    (read-only for tenants); rows with a value are visible to that tenant only.
  * Tenant users never get System Manager and cannot change global settings.
"""

import frappe
from frappe import _

from .isolation_list import GUARDED_DOCTYPES, PROTECTED_SINGLES, scrub

GUARDED_SET = set(GUARDED_DOCTYPES)
STAFF_ROLES = {"System Manager", "Administrator"}


def is_shared_pool() -> bool:
	try:
		return frappe.get_cached_doc("SaaS Settings").platform_role == "Shared Pool"
	except Exception:
		return False


def user_tenant(user: str | None = None) -> str | None:
	user = user or frappe.session.user
	if user in ("Administrator", "Guest"):
		return None
	cached = frappe.cache.hget("nsaas_user_tenant", user)
	if cached is not None:
		return cached or None
	t = ""
	if frappe.db.has_column("User", "nsaas_tenant"):
		t = frappe.db.get_value("User", user, "nsaas_tenant") or ""
	frappe.cache.hset("nsaas_user_tenant", user, t)
	return t or None


def _tenant_scope(user):
	"""Return tenant id if `user` must be restricted, else None."""
	if not is_shared_pool():
		return None
	t = user_tenant(user)
	if not t:
		return None  # platform staff
	return t


# ------------------------------------------------------------- query conditions
def _make_pqc(doctype):
	def pqc(user=None, doctype_=None, **kwargs):
		t = _tenant_scope(user or frappe.session.user)
		if not t:
			return ""
		tbl = f"`tab{doctype}`"
		if doctype == "User":
			return f"({tbl}.nsaas_tenant = {frappe.db.escape(t)} or {tbl}.name = {frappe.db.escape(user or frappe.session.user)})"
		return f"({tbl}.nsaas_tenant = {frappe.db.escape(t)} or ifnull({tbl}.nsaas_tenant, '') = '')"

	pqc.__name__ = f"pqc_{scrub(doctype)}"
	return pqc


for _dt in GUARDED_DOCTYPES:
	globals()[f"pqc_{scrub(_dt)}"] = _make_pqc(_dt)


# ------------------------------------------------------------- doc permission
def has_permission(doc, ptype=None, user=None, *args, **kwargs):
	user = user or frappe.session.user
	t = _tenant_scope(user)
	if not t:
		return True
	if doc.doctype in PROTECTED_SINGLES or doc.doctype in _extra_protected():
		return ptype in (None, "read", "print")
	if doc.doctype not in GUARDED_SET:
		return True
	if ptype == "create" or doc.get("__islocal") or doc.is_new():
		return True
	owner_tenant = doc.get("nsaas_tenant")
	if doc.doctype == "User" and doc.name == user:
		return True
	if not owner_tenant:
		# shared seed data: readable, not writable
		return ptype in (None, "read", "select", "print", "report", "export")
	return owner_tenant == t


def _extra_protected():
	raw = frappe.get_cached_doc("SaaS Settings").protected_singles or ""
	return {x.strip() for x in raw.split(",") if x.strip()}


# ------------------------------------------------------------- stamping
def stamp(doc, method=None):
	if doc.doctype not in GUARDED_SET or doc.doctype == "User":
		return
	if not is_shared_pool():
		return
	t = user_tenant()
	if t and doc.meta.has_field("nsaas_tenant") and not doc.get("nsaas_tenant"):
		doc.nsaas_tenant = t


def ensure_isolation_fields():
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	fields = {}
	for dt in GUARDED_DOCTYPES:
		if not frappe.db.exists("DocType", dt):
			continue
		fields[dt] = [
			{
				"fieldname": "nsaas_tenant",
				"label": "SaaS Tenant",
				"fieldtype": "Data",
				"read_only": 1,
				"hidden": 1,
				"search_index": 1,
				"no_copy": 1,
				"insert_after": "name" if dt != "User" else "email",
			}
		]
	create_custom_fields(fields, update=True)
	frappe.cache.delete_value("nsaas_user_tenant")


def clear_user_cache(user: str | None = None):
	if user:
		frappe.cache.hdel("nsaas_user_tenant", user)
	else:
		frappe.cache.delete_value("nsaas_user_tenant")
