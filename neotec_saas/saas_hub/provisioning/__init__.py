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
	return {
		"tenant_id": tenant.name,
		"status": status,
		"plan_name": plan.plan_name if plan else None,
		"max_users": plan.max_users if plan else 0,
		"max_companies": plan.max_companies if plan else 0,
		"max_storage_mb": plan.max_storage_mb if plan else 0,
		"valid_until": str(valid_until) if valid_until else None,
		"account_url": account_url(),
		"brand": frappe.db.get_single_value("SaaS Settings", "brand_name"),
	}


def push_plan(tenant: str, resume: bool = False):
	t = frappe.get_doc("SaaS Tenant", tenant)
	if t.status not in ("Active", "Suspended"):
		return
	if resume and t.status == "Suspended":
		t.db_set("status", "Active")
	get_provisioner(t).call("apply_plan", plan_payload(t))


def set_tenant_status(tenant: str, status: str):
	t = frappe.get_doc("SaaS Tenant", tenant)
	if status == "Suspended":
		t.db_set("status", "Suspended")
	payload = plan_payload(t)
	payload["status"] = status
	try:
		get_provisioner(t).call("apply_plan", payload)
	except Exception:
		frappe.log_error(title=f"Could not push status {status} to {tenant}")


def sync_usage():
	for name in frappe.get_all("SaaS Tenant", filters={"status": ["in", ["Active", "Suspended"]]}, pluck="name"):
		try:
			t = frappe.get_doc("SaaS Tenant", name)
			u = get_provisioner(t).call("usage", {"tenant_id": t.name}) or {}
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
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Usage sync failed for {name}")


@frappe.whitelist()
def retry(tenant: str):
	frappe.only_for(("System Manager", "SaaS Admin"))
	start(tenant)
	return _("Provisioning restarted")
