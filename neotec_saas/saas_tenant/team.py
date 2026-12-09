"""Users, seats and access on customer sites (dedicated tenant or shared pool).

The customer manages people as SaaS Team Member records (name, contact, job, access
profiles, limits). Each member is synced to a Frappe User:
- roles     = roles of the member's access profiles that are available on the plan
              (roles outside the profile catalog that an admin set by hand are kept)
- modules   = the plan's module blocks
- limits    = User Permissions (company / branch / warehouse / cost center / territory / POS profile)
- seats     = a member is Active only when a seat is free; otherwise Waiting For Seat and
              activated automatically when more users are bought.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, getdate, nowdate

AUTO_ROLES = {"All", "Guest", "Desk User"}
RESTRICT_FIELDS = {
	"Company": "restrict_company",
	"Branch": "restrict_branch",
	"Warehouse": "restrict_warehouse",
	"Cost Center": "restrict_cost_center",
	"Territory": "restrict_territory",
	"POS Profile": "restrict_pos_profile",
}
POOL_FORBIDDEN_ROLES = {"System Manager", "Administrator"}


# ------------------------------------------------------------------ pure helpers (offline-tested)
def count_seats(users: list, viewers: set, free_viewers: int) -> dict:
	"""users: enabled system users; viewers: those that qualify for a view-only seat."""
	v = len([u for u in users if u in viewers])
	over = max(v - max(cint(free_viewers), 0), 0)
	return {"full": len(users) - v + over, "viewers": v, "viewers_free_used": v - over}


def sod_conflicts(chosen: list, conflicts: dict) -> list:
	"""Pairs of chosen profiles that should not be combined. conflicts: {profile: [profiles]}."""
	out = set()
	for a in chosen:
		for b in conflicts.get(a) or []:
			if b in chosen and a != b:
				out.add(tuple(sorted((a, b))))
	return sorted(out)


def allowed_restrictions(profiles: list) -> set:
	"""Restriction types any of the member's profiles allows (dicts with restrict_* flags)."""
	return {k for k, f in RESTRICT_FIELDS.items() if any(cint(p.get(f)) for p in profiles)}


# ------------------------------------------------------------------ site state
def _settings():
	return frappe.get_cached_doc("SaaS Settings")


def platform_role() -> str:
	try:
		return _settings().platform_role or "Standalone"
	except Exception:
		return "Standalone"


def is_pool() -> bool:
	return platform_role() == "Shared Pool"


def state(tid: str | None = None) -> dict:
	if is_pool():
		row = frappe.db.get_value(
			"SaaS Tenant Company", tid,
			["max_users", "free_viewer_users", "seat_price", "app_modules_json", "account_url", "company", "admin_user", "plan_name"],
			as_dict=True,
		) or frappe._dict()
		owner = row.admin_user
	else:
		row = _settings()
		owner = None
	try:
		mods = json.loads(row.get("app_modules_json") or "[]")
	except Exception:
		mods = []
	return frappe._dict(
		max_users=cint(row.get("max_users")),
		free_viewer_users=cint(row.get("free_viewer_users")),
		seat_price=row.get("seat_price"),
		app_modules=mods,
		uses_catalog=bool(mods),
		account_url=row.get("account_url"),
		company=row.get("company") if is_pool() else None,
		owner=owner,
		plan=row.get("plan_name"),
	)


def module_keys(tid=None):
	st = state(tid)
	return {m.get("key") for m in st.app_modules} if st.uses_catalog else None


def available_profiles(tid=None) -> list:
	"""Profiles a member can be given on this plan (managed + the customer's own)."""
	keys = module_keys(tid)
	rows = frappe.get_all(
		"SaaS Access Profile", filters={"enabled": 1},
		fields=["name", "profile_key", "title", "title_ar", "icon", "app_module", "is_admin", "view_only", "managed", "nsaas_tenant",
			"sort_order", "description", "description_ar", *RESTRICT_FIELDS.values()],
		order_by="sort_order asc, title asc",
	)
	out = []
	for p in rows:
		if p.nsaas_tenant and p.nsaas_tenant != tid:
			continue
		if not is_pool() and p.nsaas_tenant:
			continue
		if keys is not None and p.app_module and p.app_module not in keys:
			continue
		doc = frappe.get_cached_doc("SaaS Access Profile", p.name)
		p["roles"] = _existing_roles([r.role for r in doc.roles])
		p["conflicts_with"] = [r.profile for r in doc.get("conflicts_with") or []]
		out.append(p)
	return out


def _existing_roles(roles) -> list:
	roles = [r for r in roles if r not in AUTO_ROLES]
	if not roles:
		return []
	have = set(frappe.get_all("Role", filters={"name": ["in", roles], "disabled": 0}, pluck="name"))
	out = [r for r in roles if r in have]
	if is_pool():
		out = [r for r in out if r not in POOL_FORBIDDEN_ROLES]
	return out


def allowed_roles(tid=None) -> set:
	"""Roles the customer may hand out (custom profiles may only use these)."""
	out = set()
	for p in available_profiles(tid if tid is not None else _session_tid()):
		if p.managed:
			out.update(p["roles"])
	if not out:  # no catalog pushed yet: fall back to the pool's legacy list
		raw = _settings().shared_tenant_roles or ""
		out = {r.strip() for r in raw.split(",") if r.strip()} - POOL_FORBIDDEN_ROLES
	return out


def managed_roles() -> set:
	"""Every role that any profile grants: the set that member sync controls."""
	return set(frappe.get_all("SaaS Access Profile Role", filters={"parenttype": "SaaS Access Profile"}, pluck="role", distinct=True))


def _session_tid():
	if not is_pool():
		return None
	from .isolation import user_tenant

	return user_tenant()


def _tenant_users(tid):
	f = {"enabled": 1, "user_type": "System User", "name": ["not in", ["Administrator", "Guest"]]}
	if is_pool():
		f["nsaas_tenant"] = tid
	return frappe.get_all("User", filters=f, pluck="name")


def _viewer_users(users, tid) -> set:
	if not users:
		return set()
	cands = set(frappe.get_all("SaaS Team Member", filters={"user": ["in", users], "seat_type": "View-only"}, pluck="user"))
	if not cands:
		return set()
	vroles = set()
	for p in available_profiles(tid):
		if p.view_only:
			vroles.update(p["roles"])
	out = set()
	for u in cands:
		roles = set(frappe.get_all("Has Role", filters={"parent": u, "parenttype": "User"}, pluck="role")) - AUTO_ROLES
		if roles <= vroles:
			out.add(u)
	return out


def seat_usage(tid=None, exclude=None) -> dict:
	st = state(tid)
	users = [u for u in _tenant_users(tid) if u != exclude]
	c = count_seats(users, _viewer_users(users, tid), st.free_viewer_users)
	c.update(max_users=st.max_users, free_viewer_users=st.free_viewer_users, available=(st.max_users - c["full"]) if st.max_users else None)
	return c


def has_seat(tid, user, view_only: bool) -> bool:
	st = state(tid)
	if not st.max_users:
		return True
	u = seat_usage(tid, exclude=user)
	if view_only and u["viewers"] < st.free_viewer_users:
		return True
	return u["full"] < st.max_users


# ------------------------------------------------------------------ member validation + sync
def validate_member(doc):
	tid = doc.nsaas_tenant if is_pool() else None
	if is_pool() and not tid:
		tid = _session_tid()
		doc.nsaas_tenant = tid
		if not tid and not frappe.flags.nsaas_system:
			frappe.throw(_("Not permitted"), frappe.PermissionError)
	doc.email = (doc.email or "").strip().lower()
	doc.full_name = " ".join(x for x in (doc.first_name, doc.last_name) if x)
	if doc.login_after and not (0 <= cint(doc.login_after) <= 23) or doc.login_before and not (0 <= cint(doc.login_before) <= 23):
		frappe.throw(_("Login hours must be between 0 and 23"))
	existing_user = frappe.db.get_value(
		"User", doc.email, ["name", "enabled", "user_type"] + (["nsaas_tenant"] if is_pool() else []), as_dict=True
	) if frappe.db.exists("User", doc.email) else None
	if existing_user and is_pool() and (existing_user.get("nsaas_tenant") or "") != (tid or ""):
		frappe.throw(_("This email already has an account with another company"))

	avail = {p.name: p for p in available_profiles(tid)}
	chosen = [r.profile for r in doc.access_profiles or []]
	missing = [c for c in chosen if c not in avail]
	if missing and not doc.is_new():
		doc.sync_message = _("Not available on your plan any more: {0}").format(", ".join(missing))
	elif missing:
		frappe.throw(_("These access profiles are not available on your plan: {0}").format(", ".join(missing)))
	active = [avail[c] for c in chosen if c in avail]
	if not active and doc.enabled:
		frappe.throw(_("Choose at least one access profile"))
	if doc.is_owner and not any(p.is_admin for p in active):
		admin = next((p for p in avail.values() if p.is_admin and p.managed), None)
		if admin:
			doc.append("access_profiles", {"profile": admin.name})
			active.append(admin)

	allowed = allowed_restrictions(active)
	pool_company = state(tid).company if is_pool() else None
	for r in list(doc.restrictions or []):
		if r.allow not in allowed:
			frappe.throw(_("The chosen access profiles do not allow limiting by {0}").format(_(r.allow)))
		if pool_company and r.allow == "Company" and r.for_value != pool_company:
			frappe.throw(_("Not permitted"), frappe.PermissionError)
		if pool_company and r.allow in ("Branch", "Warehouse", "Cost Center", "POS Profile"):
			comp = frappe.db.get_value(r.allow, r.for_value, "company") if frappe.get_meta(r.allow).has_field("company") else pool_company
			if comp and comp != pool_company:
				frappe.throw(_("Not permitted"), frappe.PermissionError)

	conflicts = sod_conflicts([p.name for p in active], {p.name: p["conflicts_with"] for p in active})
	doc.sod_warning = "\n".join(
		_("{0} and {1} should not be given to the same person").format(avail[a].title, avail[b].title) for a, b in conflicts
	) or None
	if conflicts and cint(_settings().block_sod_conflicts):
		frappe.throw(doc.sod_warning, title=_("Conflicting access"))

	view_only = bool(active) and all(p.view_only for p in active)
	doc.seat_type = "View-only" if view_only else "Full"
	if doc.valid_till and getdate(doc.valid_till) < getdate(nowdate()):
		doc.enabled = 0
	if doc.is_owner and not doc.enabled:
		frappe.throw(_("The account owner cannot be disabled"))
	# A user who already holds a seat keeps it (re-syncs never push people out); only
	# activating someone new, or moving a view-only user to full access, needs a free seat.
	holds_seat = bool(existing_user and existing_user.enabled and existing_user.user_type == "System User")
	before = None if doc.is_new() else doc.get_doc_before_save()
	upgrading = bool(before and before.seat_type == "View-only" and not view_only)
	if not doc.enabled:
		doc.status = "Disabled"
	elif holds_seat and not upgrading:
		doc.status = "Active"
	elif has_seat(tid, doc.email, view_only):
		doc.status = "Active"
	elif holds_seat:
		frappe.throw(_("All users of your plan are in use, so this user cannot get full access. Buy more users first."), title=_("User limit reached"))
	else:
		doc.status = "Waiting For Seat"
	doc.flags.nsaas_profiles = active


def sync_user(doc):
	"""Create / update the Frappe User for a member (runs in on_update)."""
	tid = doc.nsaas_tenant if is_pool() else None
	active = doc.flags.nsaas_profiles if doc.flags.nsaas_profiles is not None else [
		p for p in available_profiles(tid) if p.name in {r.profile for r in doc.access_profiles or []}
	]
	exists = frappe.db.exists("User", doc.email)
	if doc.status != "Active":
		if exists and frappe.db.get_value("User", doc.email, "enabled"):
			u = frappe.get_doc("User", doc.email)
			u.enabled = 0
			u.flags.ignore_permissions = True
			u.save(ignore_permissions=True)
		_set_msg(doc, _("Waiting for a free user seat") if doc.status == "Waiting For Seat" else _("Disabled"))
		return

	frappe.flags.nsaas_member_sync = True
	try:
		if exists:
			u = frappe.get_doc("User", doc.email)
		else:
			u = frappe.new_doc("User")
			u.email = doc.email
			u.send_welcome_email = cint(_settings().send_welcome_email if _settings().send_welcome_email is not None else 1)
			if tid:
				u.nsaas_tenant = tid
		u.first_name, u.last_name = doc.first_name, doc.last_name
		u.enabled = 1
		u.user_type = "System User"
		u.language = doc.language or "ar"
		if doc.mobile:
			u.mobile_no = doc.mobile
		for f in ("login_after", "login_before"):
			if u.meta.has_field(f):
				u.set(f, cint(doc.get(f)) or None)
		if u.meta.has_field("restrict_ip"):
			u.restrict_ip = (doc.restrict_ip or "").strip() or None

		want = set()
		for p in active:
			want.update(p["roles"])
		if doc.is_owner and not is_pool():
			want.add("System Manager")
		if any(p.is_admin for p in active) and frappe.db.exists("Role", "Tenant Admin"):
			want.add("Tenant Admin")
		controlled = managed_roles() | {"Tenant Admin"}
		keep = [r.role for r in u.get("roles") or [] if r.role not in controlled or r.role in want]
		if is_pool():
			keep = [r for r in keep if r not in POOL_FORBIDDEN_ROLES]
		u.set("roles", [])
		for r in dict.fromkeys(keep + sorted(want)):
			u.append("roles", {"role": r})

		from .guard import _set_blocks, blocked_modules

		_set_blocks(u, blocked_modules(tid))
		u.flags.nsaas_seat_ok = True
		u.flags.ignore_permissions = True
		if exists:
			u.save(ignore_permissions=True)
		else:
			u.insert(ignore_permissions=True)
		_sync_permissions(doc, tid)
		if not doc.user:
			doc.db_set("user", doc.email, update_modified=False)
		if is_pool():
			from .isolation import clear_user_cache

			clear_user_cache(doc.email)
		_set_msg(doc, _("In sync"))
	finally:
		frappe.flags.nsaas_member_sync = False


def _set_msg(doc, msg):
	if doc.sync_message != msg:
		doc.db_set("sync_message", msg, update_modified=False)


def _sync_permissions(doc, tid):
	pool_company = state(tid).company if is_pool() else None
	types = list(RESTRICT_FIELDS)
	if pool_company:
		types.remove("Company")  # the pool's company restriction is isolation, never touched here
	want = {(r.allow, r.for_value): cint(r.is_default) for r in doc.restrictions or [] if r.allow in types}
	for up in frappe.get_all("User Permission", filters={"user": doc.email, "allow": ["in", types]}, fields=["name", "allow", "for_value"]):
		if (up.allow, up.for_value) not in want:
			frappe.delete_doc("User Permission", up.name, ignore_permissions=True, force=True)
	for (allow, value), default in want.items():
		if not frappe.db.exists("User Permission", {"user": doc.email, "allow": allow, "for_value": value}):
			frappe.get_doc(
				{"doctype": "User Permission", "user": doc.email, "allow": allow, "for_value": value,
					"apply_to_all_doctypes": 1, "is_default": default}
			).insert(ignore_permissions=True)
		if allow == "POS Profile":
			pp = frappe.get_doc("POS Profile", value)
			if not any(x.user == doc.email for x in pp.get("applicable_for_users") or []):
				pp.append("applicable_for_users", {"user": doc.email, "default": default})
				pp.flags.ignore_permissions = True
				pp.save(ignore_permissions=True)
	if pool_company:
		from .setup_company import restrict_user_to_company

		restrict_user_to_company(doc.email, pool_company)
	frappe.clear_cache(user=doc.email)


def on_member_trash(doc):
	if doc.is_owner:
		frappe.throw(_("The account owner cannot be removed"))
	if frappe.db.exists("User", doc.email):
		u = frappe.get_doc("User", doc.email)
		u.enabled = 0
		u.flags.ignore_permissions = True
		u.save(ignore_permissions=True)


# ------------------------------------------------------------------ plan changes (called from apply_plan)
def apply_profiles(profiles: list):
	"""Mirror the provider's access profile catalog onto this site (managed = 1)."""
	if profiles is None:
		return
	frappe.flags.nsaas_system = True
	keep = set()
	for p in profiles:
		key = p.get("profile_key") or p.get("name")
		keep.add(key)
		doc = frappe.get_doc("SaaS Access Profile", key) if frappe.db.exists("SaaS Access Profile", key) else frappe.new_doc("SaaS Access Profile")
		if not doc.is_new() and not doc.managed:
			continue  # a customer profile with the same key: never overwrite it
		doc.update({k: p.get(k) for k in ("title", "title_ar", "icon", "app_module", "is_admin", "view_only", "sort_order", "description",
			"description_ar", *RESTRICT_FIELDS.values())})
		doc.profile_key, doc.enabled, doc.managed = key, 1, 1
		doc.set("roles", [{"role": r} for r in p.get("roles") or []])
		doc.set("conflicts_with", [])
		doc.flags.ignore_links = True
		doc.flags.ignore_permissions = True
		doc.save(ignore_permissions=True) if not doc.is_new() else doc.insert(ignore_permissions=True)
	# second pass: conflict links once every profile exists
	for p in profiles:
		key = p.get("profile_key") or p.get("name")
		if p.get("conflicts_with") and frappe.db.get_value("SaaS Access Profile", key, "managed"):
			doc = frappe.get_doc("SaaS Access Profile", key)
			doc.set("conflicts_with", [{"profile": c} for c in p["conflicts_with"] if frappe.db.exists("SaaS Access Profile", c)])
			doc.flags.ignore_links = doc.flags.ignore_permissions = True
			doc.save(ignore_permissions=True)
	for name in frappe.get_all("SaaS Access Profile", filters={"managed": 1, "name": ["not in", list(keep) or [""]]}, pluck="name"):
		frappe.db.set_value("SaaS Access Profile", name, "enabled", 0)
	frappe.clear_cache(doctype="SaaS Access Profile")


def refresh_members(tid=None):
	"""Re-sync every member (roles after a module change) and activate waiting members
	in the order they were added, as far as seats allow."""
	f = {"nsaas_tenant": tid} if is_pool() else {}
	for name in frappe.get_all("SaaS Team Member", filters=f, pluck="name", order_by="is_owner desc, creation asc"):
		try:
			m = frappe.get_doc("SaaS Team Member", name)
			m.flags.ignore_permissions = True
			m.save(ignore_permissions=True)
		except Exception:
			frappe.log_error(title=f"Team member sync failed {name}")


def ensure_owner(email: str, tid=None):
	"""Called after company setup: the signup user becomes the owner member."""
	if not email or not frappe.db.exists("User", email):
		return
	frappe.flags.nsaas_system = True
	admin = frappe.get_all("SaaS Access Profile", filters={"is_admin": 1, "enabled": 1}, pluck="name", order_by="managed desc", limit=1)
	if not admin:
		return
	if frappe.db.exists("SaaS Team Member", email):
		frappe.db.set_value("SaaS Team Member", email, "is_owner", 1)
		return
	u = frappe.db.get_value("User", email, ["first_name", "last_name", "language", "mobile_no"], as_dict=True)
	m = frappe.get_doc(
		{"doctype": "SaaS Team Member", "email": email, "first_name": u.first_name or email, "last_name": u.last_name,
			"language": "ar" if u.language == "ar" else "en", "mobile": u.mobile_no, "is_owner": 1, "enabled": 1,
			"job_title": "Owner", "nsaas_tenant": tid, "access_profiles": [{"profile": admin[0]}]}
	)
	m.flags.ignore_permissions = True
	m.insert(ignore_permissions=True)


def adopt_users(tid=None) -> int:
	"""Create member records for users that were added before v1.2 (profiles guessed from roles)."""
	profiles = available_profiles(tid)
	n = 0
	for user in _tenant_users(tid):
		if frappe.db.exists("SaaS Team Member", user):
			continue
		roles = set(frappe.get_all("Has Role", filters={"parent": user, "parenttype": "User"}, pluck="role"))
		picks = [p.name for p in profiles if p["roles"] and set(p["roles"]) <= roles] or [p.name for p in profiles if set(p["roles"]) & roles][:1]
		if not picks:
			continue
		u = frappe.db.get_value("User", user, ["first_name", "last_name", "language", "mobile_no"], as_dict=True)
		m = frappe.get_doc(
			{"doctype": "SaaS Team Member", "email": user, "first_name": u.first_name or user, "last_name": u.last_name,
				"language": "ar" if u.language == "ar" else "en", "mobile": u.mobile_no, "enabled": 1, "nsaas_tenant": tid,
				"access_profiles": [{"profile": p} for p in picks]}
		)
		m.flags.ignore_permissions = True
		m.insert(ignore_permissions=True)
		n += 1
	return n


def daily():
	"""Temporary access ends, last-login refresh."""
	today = getdate(nowdate())
	for name in frappe.get_all("SaaS Team Member", filters={"enabled": 1, "valid_till": ["<", today]}, pluck="name"):
		m = frappe.get_doc("SaaS Team Member", name)
		m.enabled = 0
		m.flags.ignore_permissions = True
		m.save(ignore_permissions=True)
		m.add_comment("Info", _("Access ended on {0}").format(m.valid_till))
	frappe.db.sql(
		"""update `tabSaaS Team Member` m join `tabUser` u on u.name = m.user
		set m.last_login = u.last_login where u.last_login is not null"""
	)
	frappe.db.commit()


# ------------------------------------------------------------------ API used by My Team (desk) and the web account page
def _scope():
	"""Tenant id for the current company administrator (None on a dedicated site)."""
	roles = set(frappe.get_roles())
	if is_pool():
		tid = _session_tid()
		if not tid or "Tenant Admin" not in roles:
			frappe.throw(_("Only your company administrator can manage users"), frappe.PermissionError)
		return tid
	if not roles & {"System Manager", "Tenant Admin"}:
		frappe.throw(_("Only your company administrator can manage users"), frappe.PermissionError)
	return None


def overview_for(tid=None) -> dict:
	st = state(tid)
	if not frappe.db.count("SaaS Team Member", {"nsaas_tenant": tid} if is_pool() else {}):
		adopt_users(tid)
	inactive_days = cint(_settings().inactive_days_alert or 45)
	cutoff = frappe.utils.add_days(nowdate(), -inactive_days)
	members = frappe.get_all(
		"SaaS Team Member", filters={"nsaas_tenant": tid} if is_pool() else {},
		fields=["name", "email", "first_name", "last_name", "full_name", "mobile", "language", "job_title", "department", "status", "enabled",
			"seat_type", "is_owner", "valid_till", "last_login", "sod_warning", "sync_message", "login_after", "login_before", "restrict_ip"],
		order_by="is_owner desc, creation asc",
	)
	for m in members:
		m["profiles"] = frappe.get_all("SaaS Team Member Profile", filters={"parent": m.name, "parenttype": "SaaS Team Member"}, pluck="profile")
		m["restrictions"] = frappe.get_all(
			"SaaS Team Member Restriction", filters={"parent": m.name, "parenttype": "SaaS Team Member"}, fields=["allow", "for_value", "is_default"]
		)
		m["inactive"] = bool(m.status == "Active" and not m.is_owner and (not m.last_login or str(m.last_login)[:10] < str(cutoff)))
	return {
		"seats": seat_usage(tid),
		"members": members,
		"profiles": available_profiles(tid),
		"modules": st.app_modules,
		"buy_url": f"{st.account_url}?buy=users" if st.account_url else None,
		"seat_price": st.seat_price,
		"inactive_days": inactive_days,
		"options": restriction_options(tid),
		"ai": (_settings().ai_mode or "Off") != "Off",
	}


def restriction_options(tid=None) -> dict:
	company = state(tid).company if is_pool() else None
	out = {}
	for dt in RESTRICT_FIELDS:
		if not frappe.db.exists("DocType", dt):
			continue
		f = {}
		meta = frappe.get_meta(dt)
		if company and meta.has_field("company"):
			f["company"] = company
		if dt == "Company" and company:
			f["name"] = company
		if meta.has_field("disabled"):
			f["disabled"] = 0
		if meta.is_tree:
			f["is_group"] = 0
		if is_pool() and not meta.has_field("company") and meta.has_field("nsaas_tenant"):
			rows = frappe.get_all(dt, filters=f, fields=["name", "nsaas_tenant"], limit=1000, order_by="name asc")
			out[dt] = [r.name for r in rows if (r.nsaas_tenant or "") in ("", tid)][:300]
			continue
		out[dt] = frappe.get_all(dt, filters=f, pluck="name", limit=300, order_by="name asc")
	return out


def save_member_for(tid, data: dict) -> dict:
	data = frappe._dict(data)
	email = (data.email or "").strip().lower()
	if not email:
		frappe.throw(_("Email is required"))
	if frappe.db.exists("SaaS Team Member", email):
		m = frappe.get_doc("SaaS Team Member", email)
		if is_pool() and m.nsaas_tenant != tid:
			frappe.throw(_("Not permitted"), frappe.PermissionError)
	else:
		m = frappe.new_doc("SaaS Team Member")
		m.email = email
		m.nsaas_tenant = tid
		m.language = _settings().default_user_language or "ar"
	for k in ("first_name", "last_name", "mobile", "language", "job_title", "department", "valid_till", "login_after", "login_before", "restrict_ip"):
		if k in data:
			m.set(k, data.get(k) or None)
	if "enabled" in data:
		m.enabled = cint(data.enabled)
	if data.get("profiles") is not None:
		profiles = json.loads(data.profiles) if isinstance(data.profiles, str) else data.profiles
		m.set("access_profiles", [{"profile": p} for p in profiles])
	if data.get("restrictions") is not None:
		rs = json.loads(data.restrictions) if isinstance(data.restrictions, str) else data.restrictions
		m.set("restrictions", [{"allow": r.get("allow"), "for_value": r.get("for_value"), "is_default": cint(r.get("is_default"))} for r in rs if r.get("for_value")])
	m.flags.ignore_permissions = True
	m.save(ignore_permissions=True)
	return {"email": m.email, "status": m.status, "seat_type": m.seat_type, "sod_warning": m.sod_warning}


def suggest_access_for(tid, job_description: str) -> dict:
	"""Neotec AI: map a plain-language job description to access profiles + limits (suggestion only)."""
	from neotec_saas.neotec_ai.client import chat
	from neotec_saas.neotec_ai.provider import parse_json

	job_description = (job_description or "").strip()[:600]
	if len(job_description) < 4:
		frappe.throw(_("Describe the job in a few words"))
	profiles = available_profiles(tid)
	catalog = [
		{"key": p.name, "title": p.title, "title_ar": p.title_ar, "description": p.description, "view_only": p.view_only,
			"admin": p.is_admin, "can_limit_by": sorted(allowed_restrictions([p]))}
		for p in profiles
	]
	sysmsg = (
		"You assign ERP access for a Saudi company. Pick the FEWEST access profiles that let the person do the job "
		"(least privilege). Never pick an admin profile unless the job is clearly managing the company. "
		"Suggest limits (branch, warehouse, POS profile, cost center, territory) only from the job text. "
		'Reply JSON only: {"profiles": [keys], "limit_by": [types], "reason_en": str, "reason_ar": str}. '
		"Profiles: " + json.dumps(catalog, ensure_ascii=False)
	)
	res = chat([{"role": "system", "content": sysmsg}, {"role": "user", "content": job_description}],
		feature="access_suggest", json_mode=True, max_tokens=400, tenant_id=tid)
	try:
		out = parse_json((res.get("message") or {}).get("content") or "")
	except Exception:
		frappe.throw(_("The AI could not suggest access for this description. Pick the profiles yourself."))
	keys = {p.name for p in profiles}
	picks = [k for k in out.get("profiles") or [] if k in keys]
	admin = {p.name for p in profiles if p.is_admin}
	if picks and set(picks) <= admin and "admin" not in job_description.lower() and "مدير" not in job_description:
		picks = [k for k in picks if k not in admin]
	return {
		"profiles": picks,
		"limit_by": [x for x in out.get("limit_by") or [] if x in RESTRICT_FIELDS],
		"reason": out.get("reason_ar") if frappe.local.lang == "ar" else out.get("reason_en"),
	}


@frappe.whitelist()
def overview():
	return overview_for(_scope())


@frappe.whitelist(methods=["POST"])
def save_member(data: str | dict):
	tid = _scope()
	data = json.loads(data) if isinstance(data, str) else data
	return save_member_for(tid, data)


@frappe.whitelist(methods=["POST"])
def set_enabled(email: str, enabled: int):
	tid = _scope()
	if email == frappe.session.user and not cint(enabled):
		frappe.throw(_("You cannot disable yourself"))
	return save_member_for(tid, {"email": email, "enabled": cint(enabled)})


@frappe.whitelist(methods=["POST"])
def suggest_access(job_description: str):
	return suggest_access_for(_scope(), job_description)


@frappe.whitelist(methods=["POST"])
def save_profile(data: str | dict):
	"""The customer's own access profile, built from roles available on their plan."""
	tid = _scope()
	d = frappe._dict(json.loads(data) if isinstance(data, str) else data)
	key = frappe.scrub(d.title or "")[:30]
	if is_pool() and tid:
		key = f"{key}_{frappe.scrub(tid)[-6:]}"
	if frappe.db.exists("SaaS Access Profile", key):
		doc = frappe.get_doc("SaaS Access Profile", key)
		if doc.managed or (is_pool() and doc.nsaas_tenant != tid):
			frappe.throw(_("A profile with this name already exists"))
	else:
		doc = frappe.new_doc("SaaS Access Profile")
		doc.profile_key = key
		doc.nsaas_tenant = tid
	doc.title, doc.title_ar = d.title, d.title_ar
	doc.view_only = 0
	doc.set("roles", [{"role": r} for r in (json.loads(d.roles) if isinstance(d.roles, str) else d.roles or [])])
	for k, f in RESTRICT_FIELDS.items():
		doc.set(f, cint(k in (d.limit_by or [])))
	doc.flags.ignore_permissions = True
	doc.save(ignore_permissions=True)
	return {"name": doc.name}


@frappe.whitelist()
def assignable_roles():
	return sorted(allowed_roles(_scope()))
