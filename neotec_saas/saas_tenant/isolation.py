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
def _stored_tenant(doc):
	"""Owner tenant as stored in the database - never trust the value the client sent."""
	if doc.is_new() or doc.get("__islocal") or not doc.name:
		return doc.get("nsaas_tenant")
	if not frappe.db.has_column(doc.doctype, "nsaas_tenant"):
		return None
	return frappe.db.get_value(doc.doctype, doc.name, "nsaas_tenant")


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
	if doc.doctype == "User" and doc.name == user:
		return True
	owner_tenant = _stored_tenant(doc)
	if not owner_tenant:
		# shared seed data: readable, not writable
		return ptype in (None, "read", "select", "print", "report", "export")
	return owner_tenant == t


def _extra_protected():
	raw = frappe.get_cached_doc("SaaS Settings").protected_singles or ""
	return {x.strip() for x in raw.split(",") if x.strip()}


def tenant_company(tenant_id: str) -> str | None:
	return frappe.db.get_value("SaaS Tenant Company", tenant_id, "company")


# ------------------------------------------------------------- server-side enforcement
def stamp(doc, method=None):
	"""before_insert: tenant users always create rows for their own tenant (client value ignored)."""
	if doc.doctype not in GUARDED_SET or not is_shared_pool():
		return
	t = user_tenant()
	if t and doc.meta.has_field("nsaas_tenant"):
		doc.nsaas_tenant = t


def guard_update(doc, method=None):
	"""validate on every doctype in a shared pool: a tenant user can only change rows that
	belong to their tenant / company as stored in the database, and can never move a row
	(or a user) to another tenant."""
	if not is_shared_pool() or frappe.flags.nsaas_system or frappe.flags.in_install or frappe.flags.in_migrate:
		return
	t = user_tenant()
	if not t:
		return  # platform staff
	if doc.doctype in GUARDED_SET and doc.meta.has_field("nsaas_tenant"):
		if doc.is_new():
			doc.nsaas_tenant = t if doc.doctype != "User" else (doc.nsaas_tenant or t)
			if doc.nsaas_tenant != t:
				frappe.throw(_("Not permitted"), frappe.PermissionError)
		else:
			stored = frappe.db.get_value(doc.doctype, doc.name, "nsaas_tenant")
			if (doc.get("nsaas_tenant") or "") != (stored or ""):
				frappe.throw(_("The tenant of a record cannot be changed"), frappe.PermissionError)
			if stored and stored != t:
				frappe.throw(_("Not permitted"), frappe.PermissionError)
	if not doc.is_new() and doc.meta.has_field("company") and frappe.db.has_column(doc.doctype, "company"):
		stored_company = frappe.db.get_value(doc.doctype, doc.name, "company")
		mine = tenant_company(t)
		if stored_company and mine and stored_company != mine:
			frappe.throw(_("Not permitted"), frappe.PermissionError)


def on_user_update(doc, method=None):
	clear_user_cache(doc.name)


def ensure_isolation_fields():
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	fields = {}
	for dt in GUARDED_DOCTYPES:
		if not frappe.db.exists("DocType", dt) or frappe.get_meta(dt).get_field("nsaas_tenant"):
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
