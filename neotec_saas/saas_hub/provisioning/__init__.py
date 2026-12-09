"""Provisioning entry points used by the API, billing engine and scheduler."""

import frappe
from frappe import _
from frappe.utils import get_url

from .base import ManualProvisioner, Provisioner
from .frappe_cloud import FrappeCloudProvisioner
from .local_bench import LocalBenchProvisioner
from .shared_pool import SharedPoolProvisioner

PROVISIONERS = {
	"Frappe Cloud": FrappeCloudProvisioner,
	"Local Bench": LocalBenchProvisioner,
	"Shared Pool": SharedPoolProvisioner,
	"Manual": ManualProvisioner,
}


def control_plane_url():
	return (frappe.db.get_single_value("SaaS Settings", "portal_base_url") or get_url()).rstrip("/")


def account_url():
	return f"{control_plane_url()}/cloud"


def get_provisioner(tenant) -> Provisioner:
	if tenant.tenancy_mode == "Shared Database":
		tenant.provisioner = "Shared Pool"
	if not tenant.provisioner:
		tenant.provisioner = frappe.db.get_single_value("SaaS Settings", "dedicated_provisioner") or "Frappe Cloud"
	return PROVISIONERS[tenant.provisioner](tenant)


def start(tenant: str):
	t = frappe.get_doc("SaaS Tenant", tenant)
	if t.status not in ("Pending", "Failed"):
		return
	t.status = "Provisioning"
	get_provisioner(t)  # sets provisioner
	# reset failed steps so they run again
	for row in t.steps:
		if row.status in ("Failed", "Running"):
			row.status, row.message = "Pending", None
	t.save(ignore_permissions=True)
	frappe.enqueue("neotec_saas.saas_hub.provisioning.run", queue="long", timeout=2400, tenant=tenant, enqueue_after_commit=True)


def run(tenant: str):
	lock = f"nsaas_provision_lock:{tenant}"
	if frappe.cache.get_value(lock):
		return
	frappe.cache.set_value(lock, 1, expires_in_sec=1800)
	try:
		t = frappe.get_doc("SaaS Tenant", tenant)
		if t.status != "Provisioning":
			return
		get_provisioner(t).advance()
	finally:
		frappe.cache.delete_value(lock)


def tick():
	"""Every minute: advance tenants waiting on remote work (site creation, company setup)."""
	if frappe.db.get_single_value("SaaS Settings", "platform_role") != "Control Plane":
		return
	for name in frappe.get_all("SaaS Tenant", filters={"status": "Provisioning"}, pluck="name", limit=50):
		if not frappe.cache.get_value(f"nsaas_provision_lock:{name}"):
			frappe.enqueue("neotec_saas.saas_hub.provisioning.run", queue="long", timeout=2400, tenant=name, job_id=f"nsaas_prov_{name}", deduplicate=True)


def plan_payload(tenant) -> dict:
	sub = frappe.db.get_value(
		"SaaS Subscription", tenant.subscription, ["status", "current_period_end", "trial_end"], as_dict=True
	) if tenant.subscription else None
	plan = frappe.get_cached_doc("SaaS Plan", tenant.plan) if tenant.plan else None
	status = "Active"
	valid_until = None
	if sub:
		status = {"Trial": "Trial", "Active": "Active", "Past Due": "Past Due", "Suspended": "Suspended", "Cancelled": "Read Only"}.get(sub.status, "Active")
		valid_until = sub.trial_end if sub.status == "Trial" else sub.current_period_end
	if tenant.status == "Suspended":
		status = "Suspended"
	from neotec_saas.saas_hub.catalog import tenant_payload, uses_catalog

	sub_doc = frappe.get_doc("SaaS Subscription", tenant.subscription) if tenant.subscription else None
	extra = tenant_payload(sub_doc, plan.name) if plan else {}
	if plan and not uses_catalog():
		extra["allowed_modules"] = frappe.get_all(
			"SaaS Plan Module", filters={"parent": plan.name, "parenttype": "SaaS Plan"}, pluck="module"
		)
	max_users = (sub_doc.total_users if sub_doc and sub_doc.total_users else (plan.max_users if plan else 0))
	return {
		**extra,
		"tenant_id": tenant.name,
		"owner_email": tenant.admin_email,
		"buy_users_url": f"{account_url()}?tenant={tenant.name}&buy=users",
		"ai_enabled": bool(plan.ai_enabled) if plan else False,
		"theme": theme_payload(),
		"status": status,
		"plan_name": plan.plan_name if plan else None,
		"max_users": max_users,
		"max_companies": plan.max_companies if plan else 0,
		"max_storage_mb": plan.max_storage_mb if plan else 0,
		"valid_until": str(valid_until) if valid_until else None,
		"account_url": account_url(),
		"brand": frappe.db.get_single_value("SaaS Settings", "brand_name"),
	}


def theme_payload() -> dict:
	"""Brand colour + logo pushed to customer ERPs (SaaS Website > Theme)."""
	try:
		w = frappe.get_cached_doc("SaaS Website")
	except Exception:
		return {}
	if not w.apply_to_tenants:
		return {}
	logo = w.logo or ""
	if logo and logo.startswith("/"):
		logo = control_plane_url() + logo
	return {"primary": w.primary_color or "", "logo": logo}


def push_theme_to_all():
	for name in frappe.get_all("SaaS Tenant", filters={"status": "Active"}, pluck="name"):
		frappe.enqueue("neotec_saas.saas_hub.provisioning.push_plan", tenant=name, enqueue_after_commit=True)


def push_plan(tenant: str, resume: bool = False):
	t = frappe.get_doc("SaaS Tenant", tenant)
	if t.status not in ("Active", "Suspended"):
		return
	prov = get_provisioner(t)
	if resume and t.status == "Suspended":
		try:
			prov.set_active(True)
		except Exception:
			frappe.log_error(title=f"Could not reactivate {tenant} on Frappe Cloud")
		t.db_set("status", "Active")
	prov.call("apply_plan", plan_payload(t))


def set_tenant_status(tenant: str, status: str):
	t = frappe.get_doc("SaaS Tenant", tenant)
	if status == "Suspended":
		t.db_set("status", "Suspended")
	payload = plan_payload(t)
	payload["status"] = status
	prov = get_provisioner(t)
	try:
		prov.call("apply_plan", payload)
	except Exception:
		frappe.log_error(title=f"Could not push status {status} to {tenant}")
	if status == "Suspended":
		try:
			prov.set_active(False)  # enforced by the host, not by the customer's own site
		except Exception:
			frappe.log_error(title=f"Could not deactivate {tenant} on Frappe Cloud")


def _limit_problems(t, u) -> str:
	plan = frappe.get_cached_doc("SaaS Plan", t.plan) if t.plan else None
	if not plan:
		return ""
	issues = []
	if plan.max_companies and (u.get("companies") or 0) > plan.max_companies:
		issues.append(f"companies {u.get('companies')}/{plan.max_companies}")
	if plan.max_storage_mb and (u.get("storage_mb") or 0) > plan.max_storage_mb:
		issues.append(f"storage {u.get('storage_mb')}/{plan.max_storage_mb} MB")
	allowed_users = (frappe.db.get_value("SaaS Subscription", t.subscription, "total_users") if t.subscription else 0) or plan.max_users
	if allowed_users and (u.get("users") or 0) > allowed_users:
		issues.append(f"users {u.get('users')}/{allowed_users}")
	for app in u.get("missing_apps") or []:
		issues.append(f"app {app} needed by a module is not installed")
	if u.get("plan_state") and u["plan_state"].get("max_users") not in (None, allowed_users):
		issues.append("limits on the site differ from the plan (re-applied)")
	return "Over plan: " + ", ".join(issues) if issues else "OK"


def sync_usage():
	"""Daily: pull usage, re-assert the plan on every site, and flag tenants over their limits."""
	for name in frappe.get_all("SaaS Tenant", filters={"status": ["in", ["Active", "Suspended"]]}, pluck="name"):
		try:
			t = frappe.get_doc("SaaS Tenant", name)
			prov = get_provisioner(t)
			u = prov.call("usage", {"tenant_id": t.name}) or {}
			if t.status == "Active":
				prov.call("apply_plan", plan_payload(t))  # undo any local tampering with limits
			problems = _limit_problems(t, u)
			if problems != (t.limit_status or "") and problems.startswith("Over plan"):
				frappe.get_doc({"doctype": "Comment", "comment_type": "Info", "reference_doctype": "SaaS Tenant",
					"reference_name": t.name, "content": problems}).insert(ignore_permissions=True)
			t.db_set("limit_status", problems, update_modified=False)
			t.db_set(
				{
					"usage_users": u.get("users"),
					"usage_companies": u.get("companies"),
					"usage_storage_mb": u.get("storage_mb"),
					"usage_invoices": u.get("sales_invoices"),
					"zatca_status": u.get("zatca"),
					"usage_synced_on": frappe.utils.now_datetime(),
				},
				update_modified=False,
			)
			today = frappe.utils.nowdate()
			if not frappe.db.exists("SaaS Usage Log", {"tenant": t.name, "log_date": today}):
				frappe.get_doc(
					{
						"doctype": "SaaS Usage Log", "tenant": t.name, "log_date": today, "plan": t.plan,
						"users": u.get("users"), "companies": u.get("companies"), "storage_mb": u.get("storage_mb"),
						"sales_invoices": u.get("sales_invoices"), "documents_month": u.get("documents_month"),
					}
				).insert(ignore_permissions=True)
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Usage sync failed for {name}")


@frappe.whitelist()
def retry(tenant: str):
	frappe.only_for(("System Manager", "SaaS Admin"))
	start(tenant)
	return _("Provisioning restarted")
