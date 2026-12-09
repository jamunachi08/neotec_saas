"""Endpoints the control plane calls on tenant / pool sites (HMAC-signed), plus SSO + team mgmt."""

import json

import frappe
from frappe import _
from frappe.utils import cint, now_datetime

from neotec_saas.utils.hmac_auth import read_sso_token, site_secret, verify_signed_request



# ------------------------------------------------------------------ link
@frappe.whitelist(methods=["POST"])
def claim(secret: str, control_plane_url: str, tenant_id: str, account_url: str | None = None, force: int = 0):
	"""Called once, as Administrator, right after the site is created (customers never are Administrator)."""
	if frappe.session.user != "Administrator":
		frappe.throw(_("Only the site Administrator can link this site"), frappe.PermissionError)
	s = frappe.get_single("SaaS Settings")
	if s.tenant_id and s.tenant_id != tenant_id and not cint(force):
		frappe.throw(_("This site is already linked to tenant {0}").format(s.tenant_id))
	if s.platform_role in ("Standalone", None, ""):
		s.platform_role = "Dedicated Tenant"
	s.control_plane_url = control_plane_url
	s.tenant_id = tenant_id
	s.tenant_secret = secret
	s.account_url = account_url
	s.claimed_on = now_datetime()
	s.flags.ignore_permissions = True
	frappe.flags.nsaas_system = True
	s.save()
	frappe.db.commit()
	return {"ok": True, "site": frappe.local.site}


def seal_secret_local():
	"""bench execute variant (Local Bench provisioner)."""
	if frappe.conf.get("neotec_saas_secret"):
		frappe.db.set_value("SaaS Settings", None, "tenant_secret", None)
		frappe.db.delete("__Auth", {"doctype": "SaaS Settings", "fieldname": "tenant_secret"})
		frappe.db.commit()


@frappe.whitelist(allow_guest=True, methods=["POST"])
def seal_secret():
	"""Signed by the control plane after it wrote the secret into site_config (outside the
	database, where nobody with System Manager on this site can read it): drop the DB copy."""
	verify_signed_request()
	if frappe.conf.get("neotec_saas_secret"):
		frappe.db.set_value("SaaS Settings", None, "tenant_secret", None)
		frappe.db.delete("__Auth", {"doctype": "SaaS Settings", "fieldname": "tenant_secret"})
		frappe.db.commit()
		return {"sealed": True}
	return {"sealed": False}


# ------------------------------------------------------------------ bootstrap
def _job_key(tenant_id):
	return f"nsaas_bootstrap:{tenant_id}"


@frappe.whitelist(allow_guest=True, methods=["POST"])
def bootstrap():
	payload = verify_signed_request()
	return _enqueue_setup(payload, "neotec_saas.saas_tenant.setup_company.run_bootstrap")


@frappe.whitelist(allow_guest=True, methods=["POST"])
def provision_company():
	payload = verify_signed_request()
	if frappe.get_cached_doc("SaaS Settings").platform_role != "Shared Pool":
		frappe.throw(_("This site is not a shared pool"))
	return _enqueue_setup(payload, "neotec_saas.saas_tenant.setup_company.run_shared")


def _enqueue_setup(payload, method):
	tid = payload.get("tenant_id")
	if not tid:
		frappe.throw(_("tenant_id missing"))
	state = frappe.cache.get_value(_job_key(tid)) or {}
	if state.get("status") in ("queued", "running", "done"):
		return state
	state = {"status": "queued", "message": "Queued"}
	frappe.cache.set_value(_job_key(tid), state, expires_in_sec=86400)
	frappe.enqueue(method, queue="long", timeout=1800, payload=payload, job_id=f"nsaas_setup_{tid}", deduplicate=True)
	return state


@frappe.whitelist(allow_guest=True, methods=["POST"])
def bootstrap_status():
	payload = verify_signed_request()
	return frappe.cache.get_value(_job_key(payload.get("tenant_id"))) or {"status": "unknown"}


def set_job_state(tenant_id, status, message=None, error=None):
	frappe.cache.set_value(_job_key(tenant_id), {"status": status, "message": message, "error": error}, expires_in_sec=86400)


# ------------------------------------------------------------------ plan / usage
@frappe.whitelist(allow_guest=True, methods=["POST"])
def apply_plan():
	payload = verify_signed_request()
	return apply_plan_local(payload)


def apply_plan_local(payload: dict | str):
	if isinstance(payload, str):
		payload = json.loads(payload)
	frappe.flags.nsaas_system = True
	s = frappe.get_single("SaaS Settings")
	vals = {
		"status": payload.get("status") or "Active",
		"plan_name": payload.get("plan_name"),
		"valid_until": payload.get("valid_until"),
		"max_users": cint(payload.get("max_users")),
		"max_storage_mb": cint(payload.get("max_storage_mb")),
		"account_url": payload.get("account_url"),
	}
	modules = ",".join(payload.get("allowed_modules") or [])
	team_vals = {
		"free_viewer_users": cint(payload.get("free_viewer_users")),
		"seat_price": payload.get("seat_price") or 0,
		"app_modules_json": json.dumps(payload.get("app_modules") or [], ensure_ascii=False),
	}
	if "ai_enabled" in payload and (s.ai_mode or "Off") in ("Off", "Managed by control plane"):
		s.db_set("ai_mode", "Managed by control plane" if payload.get("ai_enabled") else "Off")
	theme = payload.get("theme") or {}
	if theme:
		s.db_set({"theme_primary": theme.get("primary") or "", "theme_logo": theme.get("logo") or ""})
	if s.platform_role == "Shared Pool":
		tid = payload.get("tenant_id")
		if not frappe.db.exists("SaaS Tenant Company", tid):
			frappe.throw(_("Unknown tenant {0}").format(tid))
		frappe.db.set_value("SaaS Tenant Company", tid, dict(vals, allowed_modules=modules, **team_vals))
		from .guard import apply_module_limits

		apply_module_limits(tid)
		_after_plan(payload, tid)
	else:
		s.db_set(
			{
				"tenant_status": vals["status"],
				"plan_name": vals["plan_name"],
				"valid_until": vals["valid_until"],
				"max_users": vals["max_users"],
				"max_companies": cint(payload.get("max_companies")),
				"max_storage_mb": vals["max_storage_mb"],
				"account_url": vals["account_url"],
				"allowed_modules": modules,
				**team_vals,
			}
		)
		frappe.clear_document_cache("SaaS Settings", "SaaS Settings")
		from .guard import apply_module_limits

		apply_module_limits(None)
		_after_plan(payload, None)
	frappe.db.commit()
	return {"ok": True}


def _after_plan(payload, tid):
	"""Access profiles, the owner member, then members: roles re-synced when the plan's
	modules / seats changed, and members waiting for a seat activated when seats were bought."""
	import hashlib

	from . import team

	frappe.flags.nsaas_system = True
	if "access_profiles" in payload:
		team.apply_profiles(payload.get("access_profiles") or [])
	owner = payload.get("owner_email")
	if tid:
		owner = frappe.db.get_value("SaaS Tenant Company", tid, "admin_user") or owner
	if owner:
		team.ensure_owner(owner.lower(), tid)
	sig = hashlib.sha1(
		json.dumps([payload.get(k) for k in ("allowed_modules", "app_modules", "access_profiles", "max_users", "free_viewer_users")], sort_keys=True, default=str).encode()
	).hexdigest()
	key = f"nsaas_team_sig:{tid or 'site'}"
	waiting = frappe.db.exists("SaaS Team Member", {"status": "Waiting For Seat", **({"nsaas_tenant": tid} if tid else {})})
	if frappe.cache.get_value(key) != sig or waiting:
		team.refresh_members(tid)
		frappe.cache.set_value(key, sig, expires_in_sec=7 * 86400)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def usage():
	payload = verify_signed_request()
	s = frappe.get_cached_doc("SaaS Settings")
	out = {}
	if s.platform_role == "Shared Pool":
		tid = payload.get("tenant_id")
		company = frappe.db.get_value("SaaS Tenant Company", tid, "company")
		out["users"] = frappe.db.count("User", {"enabled": 1, "user_type": "System User", "nsaas_tenant": tid})
		out["companies"] = 1
		out["sales_invoices"] = frappe.db.count("Sales Invoice", {"company": company, "docstatus": 1})
		out["storage_mb"] = round(
			(frappe.db.sql(
				"""select coalesce(sum(f.file_size),0) from `tabFile` f
				where f.owner in (select name from `tabUser` where nsaas_tenant=%s)""", tid,
			)[0][0] or 0) / 1048576, 2,
		)
		frappe.db.set_value("SaaS Tenant Company", tid, "users_count", out["users"], update_modified=False)
		companies = [company]
	else:
		out["users"] = frappe.db.count("User", {"enabled": 1, "user_type": "System User", "name": ["not in", ["Administrator", "Guest"]]})
		out["companies"] = frappe.db.count("Company")
		out["sales_invoices"] = frappe.db.count("Sales Invoice", {"docstatus": 1})
		db = frappe.db.sql(
			"select coalesce(sum(data_length+index_length),0) from information_schema.tables where table_schema=%s",
			frappe.conf.db_name,
		)[0][0] or 0
		files = frappe.db.sql("select coalesce(sum(file_size),0) from `tabFile`")[0][0] or 0
		out["storage_mb"] = round((float(db) + float(files)) / 1048576, 2)
		companies = frappe.get_all("Company", pluck="name")
	month_start = frappe.utils.get_first_day(frappe.utils.nowdate())
	docs = 0
	for dt in ("Sales Invoice", "POS Invoice", "Purchase Invoice", "Payment Entry", "Journal Entry", "Delivery Note", "Purchase Receipt", "Stock Entry"):
		if frappe.db.table_exists(dt):
			flt_ = {"docstatus": 1, "creation": [">=", month_start]}
			if s.platform_role == "Shared Pool":
				flt_["company"] = ["in", companies]
			docs += frappe.db.count(dt, flt_)
	out["documents_month"] = docs
	from .team import seat_usage, state

	tid_ = payload.get("tenant_id") if s.platform_role == "Shared Pool" else None
	seats = seat_usage(tid_)
	out["users"], out["viewers"] = seats["full"], seats["viewers"]
	installed = set(frappe.get_installed_apps())
	out["missing_apps"] = sorted({m.get("requires_app") for m in state(tid_).app_modules if m.get("requires_app") and m.get("requires_app") not in installed})
	if s.platform_role == "Dedicated Tenant":
		out["plan_state"] = {"status": s.tenant_status, "max_users": s.max_users, "max_companies": s.max_companies}
	devs = frappe.get_all("Fatoora Device", filters={"company": ["in", companies or [""]]}, pluck="status")
	out["zatca"] = ", ".join(sorted(set(devs))) or "Not configured"
	return out


# ------------------------------------------------------------------ SSO
@frappe.whitelist(allow_guest=True)
def sso(token: str):
	secret = site_secret()
	if not secret:
		frappe.throw(_("Site not linked"), frappe.AuthenticationError)
	email = read_sso_token(secret, token)
	if email in ("Administrator", "Guest") or not frappe.db.get_value("User", email, "enabled"):
		frappe.throw(_("User not found or disabled"), frappe.AuthenticationError)
	frappe.local.login_manager.login_as(email)
	frappe.local.response["type"] = "redirect"
	frappe.local.response["location"] = "/app"


# ------------------------------------------------------------------ team (kept for older clients; see team.py)
@frappe.whitelist()
def team():
	from .team import overview

	return overview()


@frappe.whitelist(methods=["POST"])
def invite_user(email: str, full_name: str, roles: str | list | None = None, profiles: str | list | None = None):
	from .team import _scope, available_profiles, save_member_for

	tid = _scope()
	first, _sp, last = (full_name or email).partition(" ")
	picks = json.loads(profiles) if isinstance(profiles, str) else profiles
	if not picks:
		wanted = set(json.loads(roles) if isinstance(roles, str) else roles or [])
		picks = [p.name for p in available_profiles(tid) if p["roles"] and set(p["roles"]) <= wanted]
	return save_member_for(tid, {"email": email, "first_name": first, "last_name": last, "profiles": picks})


@frappe.whitelist(methods=["POST"])
def set_user_enabled(user: str, enabled: int):
	from .team import set_enabled

	return set_enabled(user, enabled)


# ------------------------------------------------------------------ team (called by the web account page)
def _signed_team_scope():
	payload = verify_signed_request()
	frappe.set_user("Administrator")
	tid = payload.get("tenant_id") if frappe.get_cached_doc("SaaS Settings").platform_role == "Shared Pool" else None
	return payload, tid


@frappe.whitelist(allow_guest=True, methods=["POST"])
def team_overview():
	from .team import overview_for

	_p, tid = _signed_team_scope()
	return overview_for(tid)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def team_save():
	from .team import save_member_for

	p, tid = _signed_team_scope()
	return save_member_for(tid, p.get("member") or {})
