"""Module catalog, user seats and add-on pricing (control plane).

Vocabulary
- app module: a sellable bundle (e.g. Inventory) that switches on one or more ERPNext modules.
- included: part of the plan price. add-on: charged per cycle on top. trial: free until trial_end.
- seats: plan.max_users included + subscription.extra_users bought.

Pure helpers (closure, prorate, select_modules) take plain dicts so they can be tested offline.
"""

import json

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, nowdate

MODULE_FIELDS = [
	"name", "module_key", "title", "title_ar", "icon", "category", "is_core", "sort_order", "requires_app",
	"recommended_for", "addon_monthly_price", "addon_yearly_price", "trial_days", "description", "description_ar",
]


# ------------------------------------------------------------------ pure helpers
def closure(keys, cat: dict) -> list:
	"""`keys` plus everything they depend on, in catalog order. Unknown keys are dropped."""
	seen, stack = set(), [k for k in keys if k in cat]
	while stack:
		k = stack.pop()
		if k in seen:
			continue
		seen.add(k)
		stack.extend(d for d in cat[k].get("depends_on") or [] if d in cat and d not in seen)
	return [k for k in cat if k in seen]


def prorate(amount: float, start, end, today=None) -> tuple:
	"""(charge, days_left) for the rest of a billing period, inclusive of today."""
	start, end, today = getdate(start), getdate(end), getdate(today or nowdate())
	total = max((end - start).days + 1, 1)
	left = max((end - today).days + 1, 0)
	return flt(flt(amount) * left / total, 2), left


def select_modules(chosen, cat: dict, info: dict) -> list:
	"""Validate a customer's choice for a plan. Returns [{key, source}] (core + deps included).

	info: {included: set, offered: set, allow_addon: bool, max_pick: int, choice: bool}
	"""
	core = [k for k, m in cat.items() if m.get("is_core") and k in info["offered"]]
	if not info.get("choice"):
		chosen = [k for k in cat if k in info["included"]]
	keys = closure(list(chosen or []) + core, cat)
	out, picked = [], 0
	for k in keys:
		if k not in info["offered"]:
			frappe.throw(_("{0} is not available on this plan").format(cat[k].get("title") or k))
		if k in info["included"]:
			if not cat[k].get("is_core"):
				picked += 1
			out.append({"key": k, "source": "Included"})
		elif info.get("allow_addon"):
			out.append({"key": k, "source": "Add-on"})
		else:
			frappe.throw(_("{0} is not included in this plan. Choose a bigger plan to use it.").format(cat[k].get("title") or k))
	if info.get("max_pick") and picked > info["max_pick"]:
		frappe.throw(_("This plan includes {0} modules of your choice. You picked {1}.").format(info["max_pick"], picked))
	return out


# ------------------------------------------------------------------ catalog
def catalog() -> dict:
	"""Enabled modules keyed by module_key, in display order (cached per request)."""
	if getattr(frappe.local, "nsaas_catalog", None) is not None:
		return frappe.local.nsaas_catalog
	rows = frappe.get_all("SaaS App Module", filters={"enabled": 1}, fields=MODULE_FIELDS, order_by="sort_order asc, title asc")
	erp, deps = {}, {}
	for r in frappe.get_all(
		"SaaS Plan Module", filters={"parenttype": "SaaS App Module"}, fields=["parent", "module"], order_by="idx asc"
	):
		erp.setdefault(r.parent, []).append(r.module)
	for r in frappe.get_all(
		"SaaS App Module Link", filters={"parenttype": "SaaS App Module", "parentfield": "depends_on"}, fields=["parent", "app_module"]
	):
		deps.setdefault(r.parent, []).append(r.app_module)
	out = {}
	for r in rows:
		r = dict(r)
		r["erp_modules"] = erp.get(r["name"], [])
		r["depends_on"] = deps.get(r["name"], [])
		out[r["name"]] = r
	frappe.local.nsaas_catalog = out
	return out


def uses_catalog() -> bool:
	return bool(catalog())


def plan_info(plan) -> dict:
	p = frappe.get_cached_doc("SaaS Plan", plan) if isinstance(plan, str) else plan
	cat = catalog()
	apps = {a.strip() for a in (p.apps or "").split(",") if a.strip()}
	offered = {k for k, m in cat.items() if not m.get("requires_app") or m["requires_app"] in apps}
	inc = {r.app_module for r in p.get("included_app_modules") or []}
	allow_addon = bool(cint(p.allow_addon_modules))
	if not inc and not allow_addon:
		inc = set(offered)  # nothing listed and nothing sold separately = everything included
	inc |= {k for k in offered if cat[k].get("is_core")}
	return {
		"plan": p.name,
		"included": inc & offered,
		"offered": offered if allow_addon else (inc & offered),
		"allow_addon": allow_addon,
		"max_pick": cint(p.max_modules_at_signup),
		"choice": bool(cint(p.module_choice_at_signup)),
		"seat_monthly": flt(p.extra_user_monthly_price),
		"seat_yearly": flt(p.extra_user_yearly_price),
		"max_users": cint(p.max_users),
		"max_extra_users": cint(p.max_extra_users),
		"free_viewer_users": cint(p.free_viewer_users),
	}


def module_price(key: str, cycle: str) -> float:
	m = catalog().get(key) or {}
	return flt(m.get("addon_yearly_price") if cycle == "Yearly" else m.get("addon_monthly_price"))


def seat_price(plan, cycle: str) -> float:
	info = plan_info(plan)
	return info["seat_yearly"] if cycle == "Yearly" else info["seat_monthly"]


def public_catalog(plans: list) -> dict:
	"""What the signup page needs: modules + per-plan included/offered lists."""
	cat = catalog()
	mods = [
		{k: m.get(k) for k in ("module_key", "title", "title_ar", "icon", "category", "is_core", "description", "description_ar",
			"addon_monthly_price", "addon_yearly_price", "depends_on", "recommended_for")}
		for m in cat.values()
	]
	per_plan = {}
	for p in plans:
		info = plan_info(p["name"] if isinstance(p, dict) else p)
		per_plan[info["plan"]] = {
			"included": sorted(info["included"]), "offered": sorted(info["offered"]), "allow_addon": info["allow_addon"],
			"max_pick": info["max_pick"], "choice": info["choice"], "max_users": info["max_users"],
			"seat_monthly": info["seat_monthly"], "seat_yearly": info["seat_yearly"], "max_extra_users": info["max_extra_users"],
			"free_viewer_users": info["free_viewer_users"],
		}
	return {"modules": mods, "plans": per_plan}


# ------------------------------------------------------------------ subscription state
def active_rows(sub) -> list:
	today = getdate(nowdate())
	return [
		r for r in sub.get("app_modules") or []
		if not (r.source == "Trial" and r.trial_end and getdate(r.trial_end) < today)
	]


def active_keys(sub) -> list:
	cat = catalog()
	return [r.app_module for r in active_rows(sub) if r.app_module in cat]


def set_modules(sub, selection: list, today=None):
	"""Replace the subscription's module rows with a validated selection [{key, source}]."""
	sub.set("app_modules", [])
	for s in selection:
		sub.append("app_modules", {"app_module": s["key"], "source": s["source"], "status": "Active", "added_on": today or nowdate()})


def refresh_prices(sub):
	"""Prices and totals shown on the subscription (validate)."""
	if not sub.plan:
		return
	info = plan_info(sub.plan)
	total = 0.0
	for r in sub.get("app_modules") or []:
		r.price = module_price(r.app_module, sub.billing_cycle) if r.source == "Add-on" else 0
		if r.status == "Active":
			total += flt(r.price)
	extra = max(cint(sub.extra_users), 0)
	if info["max_extra_users"] and extra > info["max_extra_users"]:
		frappe.throw(_("This plan allows up to {0} extra users").format(info["max_extra_users"]))
	sub.extra_users = extra
	sub.total_users = info["max_users"] + extra
	sub.addons_price = flt(total + extra * seat_price(sub.plan, sub.billing_cycle), 2)


def reconcile_with_plan(sub, plan: str):
	"""After a plan change: modules now included become free; included ones the new plan
	lacks become paid add-ons when the plan sells add-ons, otherwise they are removed."""
	info = plan_info(plan)
	keep = []
	for r in sub.get("app_modules") or []:
		if r.app_module in info["included"]:
			r.source = "Included" if r.source != "Granted" else r.source
		elif r.source in ("Included",):
			if r.app_module in info["offered"]:
				r.source = "Add-on"
			else:
				continue
		elif r.app_module not in info["offered"] and r.source != "Granted":
			continue
		keep.append(r)
	present = {r.app_module for r in keep}
	for k in sorted(info["included"]):
		if catalog().get(k, {}).get("is_core") and k not in present:
			keep.append(frappe._dict(app_module=k, source="Included", status="Active", added_on=nowdate()))
	sub.set("app_modules", [])
	for r in keep:
		sub.append("app_modules", {k: r.get(k) for k in ("app_module", "source", "status", "trial_end", "added_on")})


def erp_modules(keys: list, plan=None) -> list:
	cat = catalog()
	out = []
	for k in keys:
		for m in (cat.get(k) or {}).get("erp_modules") or []:
			if m not in out:
				out.append(m)
	if plan:
		for r in frappe.get_cached_doc("SaaS Plan", plan).get("modules") or []:
			if r.module not in out:
				out.append(r.module)
	return out


# ------------------------------------------------------------------ invoices
def renewal_lines(sub, cycle: str, plan: str, start, end) -> list:
	"""Extra lines for a subscription invoice: extra users + add-on modules for the period."""
	lines = []
	users = cint(sub.pending_extra_users) if cint(sub.pending_users_set) else cint(sub.extra_users)
	if users > 0:
		rate = seat_price(plan, cycle)
		if rate:
			lines.append({"description": _("Extra users ({0} to {1})").format(start, end), "qty": users, "rate": rate})
	info = plan_info(plan)
	cat = catalog()
	for r in sub.get("app_modules") or []:
		if r.status != "Active" or r.app_module not in cat:
			continue
		paid = r.source == "Add-on" or (r.source == "Included" and r.app_module not in info["included"])
		if paid:
			rate = module_price(r.app_module, cycle)
			if rate:
				lines.append({"description": _("Module: {0} ({1} to {2})").format(cat[r.app_module]["title"], start, end), "qty": 1, "rate": rate})
	return lines


def quote(sub, add_users: int = 0, add_modules=None) -> dict:
	"""Price of buying more users / modules now, prorated to the end of the current period."""
	add_users = max(cint(add_users), 0)
	cat = catalog()
	info = plan_info(sub.plan)
	have = {r.app_module for r in sub.get("app_modules") or [] if r.status == "Active" and r.source != "Trial"}
	wanted = [k for k in closure(list(add_modules or []), cat) if k not in have]
	for k in wanted:
		if k not in info["offered"]:
			frappe.throw(_("{0} is not available on this plan").format(cat[k]["title"]))
	if info["max_extra_users"] and cint(sub.extra_users) + add_users > info["max_extra_users"]:
		frappe.throw(_("This plan allows up to {0} extra users").format(info["max_extra_users"]))
	cycle = sub.billing_cycle or "Monthly"
	charge_now = sub.status == "Active" and sub.current_period_start and sub.current_period_end
	lines, total, left = [], 0.0, 0
	if add_users:
		rate = seat_price(sub.plan, cycle)
		amt, left = prorate(rate * add_users, sub.current_period_start, sub.current_period_end) if charge_now else (0, 0)
		lines.append({"kind": "users", "qty": add_users, "full_rate": rate, "amount": amt})
		total += amt
	for k in wanted:
		inc = k in info["included"]
		rate = 0 if inc else module_price(k, cycle)
		amt, left = prorate(rate, sub.current_period_start, sub.current_period_end) if (charge_now and rate) else (0, left)
		lines.append({"kind": "module", "key": k, "title": cat[k]["title"], "title_ar": cat[k].get("title_ar"), "included": inc, "full_rate": rate, "amount": amt})
		total += amt
	return {
		"lines": lines, "amount": flt(total, 2), "days_left": left, "cycle": cycle,
		"billed_at_trial_end": sub.status == "Trial",
		"modules": wanted, "users": add_users,
	}


def buy(sub, add_users: int = 0, add_modules=None) -> dict:
	"""Add users / modules. Free or trial changes apply now; paid ones after the invoice is paid."""
	if sub.status not in ("Trial", "Active"):
		frappe.throw(_("Pay your open invoice first - changes are available once your subscription is active."))
	q = quote(sub, add_users, add_modules)
	if not q["users"] and not q["modules"]:
		frappe.throw(_("Nothing to add"))
	if q["amount"] <= 0:
		apply_addons(sub.name, q["users"], q["modules"])
		return {"applied": True, "quote": q}
	from neotec_saas.saas_hub.billing.engine import try_auto_pay

	cat = catalog()
	items = []
	for l in q["lines"]:
		if l["amount"] <= 0:
			continue
		if l["kind"] == "users":
			items.append({"description": _("{0} extra users for the remaining {1} days").format(l["qty"], q["days_left"]), "qty": 1, "rate": l["amount"]})
		else:
			items.append({"description": _("Module {0} for the remaining {1} days").format(cat[l["key"]]["title"], q["days_left"]), "qty": 1, "rate": l["amount"]})
	inv = frappe.get_doc(
		{
			"doctype": "SaaS Invoice", "customer": sub.customer, "subscription": sub.name, "tenant": sub.tenant,
			"purpose": "Add-on", "target_plan": sub.plan, "posting_date": nowdate(), "due_date": nowdate(),
			"addon_users": q["users"], "addon_modules": json.dumps(q["modules"]), "items": items,
		}
	).insert(ignore_permissions=True)
	try_auto_pay(inv)
	status = frappe.db.get_value("SaaS Invoice", inv.name, "status")
	return {"invoice": inv.name, "amount": inv.grand_total, "status": status, "quote": q}


def apply_addons(subscription: str, users: int, modules: list):
	sub = frappe.get_doc("SaaS Subscription", subscription, for_update=True)
	info = plan_info(sub.plan)
	sub.extra_users = cint(sub.extra_users) + max(cint(users), 0)
	if cint(sub.pending_users_set):
		sub.pending_extra_users = cint(sub.pending_extra_users) + max(cint(users), 0)
	rows = {r.app_module: r for r in sub.get("app_modules") or []}
	for k in modules or []:
		src = "Included" if k in info["included"] else "Add-on"
		if k in rows:
			rows[k].status, rows[k].source, rows[k].trial_end = "Active", src, None
		else:
			sub.append("app_modules", {"app_module": k, "source": src, "status": "Active", "added_on": nowdate()})
	sub.save(ignore_permissions=True)  # on_update pushes the plan to the tenant


def start_trial(sub, key: str) -> dict:
	cat = catalog()
	m = cat.get(key)
	info = plan_info(sub.plan)
	if not m or key not in info["offered"] or key in info["included"]:
		frappe.throw(_("This module cannot be tried"))
	if not cint(m.get("trial_days")):
		frappe.throw(_("This module has no free trial"))
	if any(r.app_module == key for r in sub.get("app_modules") or []):
		frappe.throw(_("You already have this module"))
	if frappe.db.exists("Comment", {"reference_doctype": "SaaS Subscription", "reference_name": sub.name, "content": ["like", f"Module trial: {key}%"]}):
		frappe.throw(_("The free trial of this module was already used"))
	end = add_days(nowdate(), cint(m["trial_days"]))
	for d in closure([key], cat):
		if not any(r.app_module == d for r in sub.get("app_modules") or []):
			sub.append("app_modules", {"app_module": d, "source": "Included" if d in info["included"] else "Trial",
				"status": "Active", "trial_end": None if d in info["included"] else end, "added_on": nowdate()})
	sub.save(ignore_permissions=True)
	sub.add_comment("Info", f"Module trial: {key} until {end}")
	return {"trial_end": str(end)}


def schedule_changes(sub, users: int | None = None, remove_modules=None, used_users: int | None = None) -> dict:
	"""Reduce users / remove modules. Trial: now. Active: from the next renewal."""
	out = {}
	info = plan_info(sub.plan)
	if users is not None:
		users = max(cint(users), 0)
		if used_users is not None and info["max_users"] + users < used_users:
			frappe.throw(_("{0} users are active. Disable users first, then reduce.").format(used_users))
		if sub.status == "Trial":
			sub.extra_users, sub.pending_users_set = users, 0
		else:
			sub.pending_users_set, sub.pending_extra_users = 1, users
		out["users"] = users
	for k in remove_modules or []:
		if catalog().get(k, {}).get("is_core"):
			frappe.throw(_("Core modules cannot be removed"))
		for r in list(sub.get("app_modules") or []):
			if r.app_module != k:
				continue
			if sub.status == "Trial" or r.source in ("Trial", "Included"):
				sub.remove(r)
			else:
				r.status = "Removing At Renewal"
	sub.save(ignore_permissions=True)
	out["effective"] = "now" if sub.status == "Trial" else str(sub.next_billing_date or "")
	return out


def on_period_renewed(sub):
	"""Subscription invoice paid: apply scheduled reductions and removals."""
	if cint(sub.pending_users_set):
		sub.extra_users, sub.pending_users_set, sub.pending_extra_users = cint(sub.pending_extra_users), 0, 0
	for r in list(sub.get("app_modules") or []):
		if r.status == "Removing At Renewal":
			sub.remove(r)


def expire_module_trials():
	"""Daily: drop module trials that ended without being bought."""
	today = getdate(nowdate())
	subs = frappe.get_all(
		"SaaS Subscription Module", filters={"source": "Trial", "trial_end": ["<", today], "parenttype": "SaaS Subscription"},
		pluck="parent", distinct=True,
	)
	for name in subs:
		try:
			sub = frappe.get_doc("SaaS Subscription", name)
			for r in list(sub.app_modules):
				if r.source == "Trial" and r.trial_end and getdate(r.trial_end) < today:
					sub.remove(r)
			sub.save(ignore_permissions=True)
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Module trial expiry failed for {name}")


# ------------------------------------------------------------------ tenant payload
def tenant_payload(sub, plan) -> dict:
	"""Modules, access profiles and seat data pushed to the customer's site."""
	cat = catalog()
	info = plan_info(plan)
	if not cat:
		return {"app_modules": [], "access_profiles": profiles_payload(), "free_viewer_users": info["free_viewer_users"],
			"seat_price": info["seat_monthly"], "allowed_modules": erp_modules([], plan)}
	if sub and sub.get("app_modules"):
		rows = active_rows(sub)
	else:  # subscriptions from before v1.2 (no module rows yet): the plan's included modules
		rows = [frappe._dict(app_module=k, source="Included", trial_end=None) for k in cat if k in info["included"]]
	keys = [r.app_module for r in rows if r.app_module in cat]
	mods = [
		{"key": r.app_module, "title": cat[r.app_module]["title"], "title_ar": cat[r.app_module].get("title_ar"),
			"icon": cat[r.app_module].get("icon"), "source": r.source, "requires_app": cat[r.app_module].get("requires_app"), "trial_end": str(r.trial_end) if r.trial_end else None,
			"erp_modules": cat[r.app_module]["erp_modules"]}
		for r in rows if r.app_module in cat
	]
	allowed = erp_modules(keys, plan)
	return {
		"app_modules": mods,
		"allowed_modules": allowed or ["__none__"],  # an empty list would mean "everything"
		"access_profiles": profiles_payload(),
		"free_viewer_users": info["free_viewer_users"],
		"seat_price": seat_price(plan, (sub.billing_cycle if sub else "Monthly") or "Monthly"),
	}


def profiles_payload() -> list:
	out = []
	for p in frappe.get_all(
		"SaaS Access Profile", filters={"enabled": 1, "managed": 0, "nsaas_tenant": ["is", "not set"]},
		fields=["name", "profile_key", "title", "title_ar", "icon", "app_module", "is_admin", "view_only", "sort_order",
			"restrict_company", "restrict_branch", "restrict_warehouse", "restrict_cost_center", "restrict_territory",
			"restrict_pos_profile", "description", "description_ar"],
	):
		doc = frappe.get_cached_doc("SaaS Access Profile", p.name)
		p = dict(p)
		p["roles"] = [r.role for r in doc.roles]
		p["conflicts_with"] = [r.profile for r in doc.get("conflicts_with") or []]
		out.append(p)
	return out


def push_all():
	"""Catalog or profile changed: re-push every active tenant."""
	for name in frappe.get_all("SaaS Tenant", filters={"status": "Active"}, pluck="name"):
		frappe.enqueue("neotec_saas.saas_hub.provisioning.push_plan", tenant=name, enqueue_after_commit=True, job_id=f"nsaas_push_{name}", deduplicate=True)
