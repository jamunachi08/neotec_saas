"""Plan limits, suspension and read-only enforcement on tenant / pool sites."""

import frappe
from frappe import _
from frappe.utils import cint, getdate, nowdate

LOG_DOCTYPES = {
	"Version", "Error Log", "Activity Log", "Access Log", "Route History", "Comment", "Communication",
	"Scheduled Job Log", "Email Queue", "Email Queue Recipient", "Notification Log", "View Log", "Session Default Settings",
	"Prepared Report", "Deleted Document", "Integration Request", "Webhook Request Log", "SaaS Tenant Company",
	"SaaS Settings", "Energy Point Log", "DefaultValue", "User Settings",
}
ALLOWED_WHEN_SUSPENDED = (
	"/api/method/login", "/api/method/logout", "/api/method/neotec_saas.saas_tenant.api.",
	"/api/method/frappe.auth", "/api/method/frappe.realtime", "/api/method/frappe.desk.form.load.getdoctype",
	"/api/method/frappe.www.login",
)


def _settings():
	return frappe.get_cached_doc("SaaS Settings")


def _role():
	try:
		return _settings().platform_role
	except Exception:
		return "Standalone"


def current_state(user: str | None = None) -> dict | None:
	"""Plan state applying to `user` on this site, or None if unmanaged."""
	role = _role()
	if role == "Dedicated Tenant":
		s = _settings()
		return {
			"status": s.tenant_status or "Active",
			"plan": s.plan_name,
			"valid_until": s.valid_until,
			"account_url": s.account_url,
			"max_users": cint(s.max_users),
			"max_companies": cint(s.max_companies),
			"max_storage_mb": cint(s.max_storage_mb),
		}
	if role == "Shared Pool":
		from .isolation import user_tenant

		t = user_tenant(user)
		if not t:
			return None
		row = frappe.db.get_value(
			"SaaS Tenant Company", t, ["status", "plan_name", "valid_until", "account_url", "max_users", "max_storage_mb"], as_dict=True
		)
		if not row:
			return None
		return {
			"status": row.status or "Active",
			"plan": row.plan_name,
			"valid_until": row.valid_until,
			"account_url": row.account_url,
			"max_users": cint(row.max_users),
			"max_companies": 1,
			"max_storage_mb": cint(row.max_storage_mb),
			"tenant_id": t,
		}
	return None


# ------------------------------------------------------------------ hooks
BUSINESS_MODULES = (
	"Accounts", "Selling", "Buying", "Stock", "Manufacturing", "Projects", "CRM", "Assets",
	"Quality Management", "Support", "Maintenance", "Subcontracting",
)


def allowed_modules(tenant_id: str | None = None) -> list:
	if tenant_id:
		raw = frappe.db.get_value("SaaS Tenant Company", tenant_id, "allowed_modules")
	else:
		raw = frappe.db.get_single_value("SaaS Settings", "allowed_modules")
	return [m.strip() for m in (raw or "").split(",") if m.strip()]


def blocked_modules(tenant_id: str | None = None) -> list:
	allowed = allowed_modules(tenant_id)
	if not allowed:
		return []
	existing = frappe.get_all("Module Def", filters={"name": ["in", list(BUSINESS_MODULES)]}, pluck="name")
	return [m for m in existing if m not in allowed]


def _set_blocks(user_doc, blocked):
	"""Replace only the business-module rows we manage; keep anything an admin set by hand."""
	keep = [r for r in user_doc.get("block_modules") or [] if r.module not in BUSINESS_MODULES]
	user_doc.set("block_modules", [])
	for r in keep:
		user_doc.append("block_modules", {"module": r.module})
	for m in blocked:
		user_doc.append("block_modules", {"module": m})


def apply_module_limits(tenant_id: str | None = None):
	blocked = blocked_modules(tenant_id)
	filters = {"user_type": "System User", "name": ["not in", ["Administrator", "Guest"]]}
	if tenant_id:
		filters["nsaas_tenant"] = tenant_id
	frappe.flags.nsaas_system = True
	for name in frappe.get_all("User", filters=filters, pluck="name"):
		u = frappe.get_doc("User", name)
		before = sorted(r.module for r in u.get("block_modules") or [] if r.module in BUSINESS_MODULES)
		if before == sorted(blocked):
			continue
		_set_blocks(u, blocked)
		u.flags.ignore_permissions = True
		u.save(ignore_permissions=True)


def apply_blocks_to_new_user(doc, method=None):
	"""User.validate: new system users inherit the plan's module limits."""
	if _role() not in ("Dedicated Tenant", "Shared Pool") or doc.name in ("Administrator", "Guest") or not doc.is_new():
		return
	tid = doc.get("nsaas_tenant") if _role() == "Shared Pool" else None
	if _role() == "Shared Pool" and not tid:
		return
	_set_blocks(doc, blocked_modules(tid))


def boot_session(bootinfo):
	try:
		mode = _settings().ai_mode or "Off"
		if mode != "Off" and frappe.session.user != "Guest" and frappe.get_roles() and "System User" == frappe.db.get_value("User", frappe.session.user, "user_type"):
			bootinfo.nsaas_ai = {"enabled": 1}
	except Exception:
		pass
	if _role() in ("Dedicated Tenant", "Shared Pool"):
		s = _settings()
		if s.theme_primary or s.theme_logo:
			bootinfo.nsaas_theme = {"primary": s.theme_primary, "logo": s.theme_logo}
	try:
		st = current_state()
	except Exception:
		st = None
	if not st:
		return
	days_left = None
	if st.get("valid_until"):
		days_left = (getdate(st["valid_until"]) - getdate(nowdate())).days
	bootinfo.nsaas = {
		"status": st["status"],
		"plan": st.get("plan"),
		"valid_until": str(st["valid_until"]) if st.get("valid_until") else None,
		"days_left": days_left,
		"account_url": st.get("account_url"),
	}


def before_request():
	if _role() not in ("Dedicated Tenant", "Shared Pool"):
		return
	user = frappe.session.user if getattr(frappe.local, "session", None) else "Guest"
	if user in ("Administrator", "Guest"):
		return
	path = frappe.request.path if getattr(frappe, "request", None) else ""
	if not (path.startswith("/app") or path.startswith("/api/")):
		return
	if any(path.startswith(p) for p in ALLOWED_WHEN_SUSPENDED):
		return
	st = current_state(user)
	if not st or st["status"] != "Suspended":
		return
	msg = _("Your subscription is suspended. Renew it to continue: {0}").format(st.get("account_url") or "")
	if path.startswith("/app") and st.get("account_url"):
		frappe.local.flags.redirect_location = st["account_url"]
		raise frappe.Redirect
	frappe.throw(msg, frappe.PermissionError, title=_("Subscription suspended"))


def block_if_read_only(doc, method=None):
	if doc.doctype in LOG_DOCTYPES or frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.nsaas_system:
		return
	if frappe.session.user == "Administrator":
		return
	if _role() not in ("Dedicated Tenant", "Shared Pool"):
		return
	st = current_state()
	if st and st["status"] in ("Read Only", "Suspended"):
		frappe.throw(
			_("Your subscription is {0}. Data is read-only until it is renewed.").format(_(st["status"])),
			title=_("Read-only"),
		)


def check_user_limit(doc, method=None):
	"""User.validate: enforce max_users for system users."""
	if frappe.flags.in_install or frappe.flags.in_setup_wizard or frappe.flags.nsaas_system:
		return
	if doc.name in ("Administrator", "Guest") or not doc.enabled or doc.user_type != "System User":
		return
	if not doc.is_new():
		before = doc.get_doc_before_save()
		if before and before.enabled and before.user_type == "System User":
			return
	st = current_state(frappe.session.user)
	if not st or not st.get("max_users"):
		return
	if _role() == "Shared Pool" and st.get("tenant_id"):
		used = frappe.db.count("User", {"enabled": 1, "user_type": "System User", "nsaas_tenant": st["tenant_id"], "name": ["!=", doc.name]})
	else:
		used = frappe.db.count("User", {"enabled": 1, "user_type": "System User", "name": ["not in", ["Administrator", "Guest", doc.name]]})
	if used >= st["max_users"]:
		frappe.throw(
			_("Your {0} plan allows {1} users. Upgrade your plan to add more.").format(st.get("plan") or "", st["max_users"]),
			title=_("User limit reached"),
		)


def check_company_limit(doc, method=None):
	if frappe.flags.in_install or frappe.flags.in_setup_wizard or frappe.flags.nsaas_system:
		return
	if _role() == "Shared Pool":
		from .isolation import user_tenant

		if user_tenant():
			frappe.throw(_("Additional companies are created from your account page."), frappe.PermissionError)
		return
	st = current_state()
	if not st or not st.get("max_companies"):
		return
	if frappe.db.count("Company") >= st["max_companies"]:
		frappe.throw(
			_("Your {0} plan allows {1} companies. Upgrade your plan to add more.").format(st.get("plan") or "", st["max_companies"]),
			title=_("Company limit reached"),
		)


def expire_locally():
	"""Daily safety net if the control plane is unreachable: trial past valid_until + 3 days -> Read Only."""
	if _role() != "Dedicated Tenant":
		return
	s = frappe.get_single("SaaS Settings")
	if s.valid_until and s.tenant_status in ("Trial", "Past Due"):
		if (getdate(nowdate()) - getdate(s.valid_until)).days > 3:
			s.db_set("tenant_status", "Read Only")
