import frappe
from frappe.utils import add_days, nowdate


def _role():
	return frappe.db.get_single_value("SaaS Settings", "platform_role") or "Standalone"


def daily():
	role = _role()
	try:
		from neotec_saas.neotec_ai.digest import send_daily

		send_daily()
	except Exception:
		frappe.log_error(title="AI digest job failed")
	if role == "Control Plane":
		from neotec_saas.saas_hub.billing.engine import run_daily_billing
		from neotec_saas.saas_hub.provisioning import sync_usage

		run_daily_billing()
		from neotec_saas.saas_hub.catalog import expire_module_trials

		expire_module_trials()
		sync_usage()
		_cleanup_signups()
	if role in ("Dedicated Tenant", "Shared Pool"):
		from neotec_saas.saas_tenant.guard import apply_module_limits, expire_locally

		expire_locally()
		try:
			from neotec_saas.saas_tenant.team import daily as team_daily

			team_daily()
		except Exception:
			frappe.log_error(title="Team daily job failed")
		if role == "Dedicated Tenant":
			apply_module_limits(None)
		else:
			for tid in frappe.get_all("SaaS Tenant Company", pluck="name"):
				apply_module_limits(tid)


def hourly():
	if _role() == "Control Plane":
		_reverify_pending_payments()


def _cleanup_signups():
	cutoff = add_days(nowdate(), -2)
	for req in frappe.get_all("SaaS Signup Request", filters={"verified": 0, "creation": ["<", cutoff]}, fields=["name", "user"]):
		try:
			if req.user and not frappe.db.get_value("User", req.user, "enabled"):
				frappe.delete_doc("User", req.user, ignore_permissions=True, force=True)
			frappe.delete_doc("SaaS Signup Request", req.name, ignore_permissions=True, force=True)
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()


def _reverify_pending_payments():
	"""Safety net for missed webhooks: re-check gateway payments pending for > 10 minutes."""
	from neotec_saas.saas_hub.billing.engine import verify_payment

	cutoff = frappe.utils.add_to_date(frappe.utils.now_datetime(), minutes=-10)
	since = frappe.utils.add_to_date(frappe.utils.now_datetime(), days=-3)
	for name in frappe.get_all(
		"SaaS Payment",
		filters={"status": "Pending", "method": "Gateway", "processed": 0, "creation": ["between", [since, cutoff]]},
		pluck="name",
		limit=100,
	):
		try:
			verify_payment(name)
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Payment re-verify failed {name}")
