"""Step-based provisioning state machine. Each step returns 'done' or 'wait'."""

import frappe
from frappe import _
from frappe.utils import now_datetime

from neotec_saas.utils.hmac_auth import signed_call

DONE, WAIT = "done", "wait"


class Provisioner:
	steps: list = []  # [(label, method_name)]

	def __init__(self, tenant):
		self.tenant = tenant
		self.settings = frappe.get_cached_doc("SaaS Settings")

	# --------------------------------------------------------------- engine
	def ensure_steps(self):
		if not self.tenant.steps:
			for label, _m in self.steps:
				self.tenant.append("steps", {"step": label, "status": "Pending"})
			self.tenant.save(ignore_permissions=True)

	def advance(self):
		self.ensure_steps()
		method_for = dict(self.steps)
		for row in self.tenant.steps:
			if row.status in ("Done", "Skipped"):
				continue
			if row.status != "Running":
				row.status, row.started_on = "Running", now_datetime()
				self.tenant.save(ignore_permissions=True)
				frappe.db.commit()
			try:
				result = getattr(self, method_for[row.step])()
			except Exception as exc:
				row.status, row.message, row.finished_on = "Failed", str(exc)[:1000], now_datetime()
				self.tenant.status = "Failed"
				self.tenant.last_error = f"{row.step}: {str(exc)[:900]}"
				self.tenant.save(ignore_permissions=True)
				frappe.db.commit()
				frappe.log_error(title=f"Provisioning {self.tenant.name} failed at {row.step}")
				return "failed"
			if result == WAIT:
				self.tenant.save(ignore_permissions=True)
				return WAIT
			row.status, row.finished_on = ("Skipped" if result == "skipped" else "Done"), now_datetime()
			self.tenant.save(ignore_permissions=True)
			frappe.db.commit()
		self.finish()
		return DONE

	def set_active(self, active: bool):
		"""Hosting-level suspend/resume; only Frappe Cloud implements it."""
		return None

	def note(self, msg):
		for row in self.tenant.steps:
			if row.status == "Running":
				row.message = str(msg)[:1000]

	def finish(self):
		self.tenant.status = "Active"
		self.tenant.provisioned_on = now_datetime()
		self.tenant.last_error = None
		self.tenant.save(ignore_permissions=True)
		frappe.db.commit()
		from neotec_saas.saas_hub.billing.engine import _notify

		_notify(self.tenant.customer, "Your ERP is ready", "welcome", {"tenant": self.tenant})

	# --------------------------------------------------------------- helpers
	def endpoint(self):
		"""(base_url, secret) used to talk to this tenant's site."""
		if self.tenant.tenancy_mode == "Shared Database":
			pool = frappe.get_doc("SaaS Pool Site", self.tenant.pool_site)
			return pool.site_url, pool.get_password("api_secret")
		return self.tenant.site_url, self.tenant.get_password("tenant_secret")

	def call(self, method, payload=None, timeout=60):
		url, secret = self.endpoint()
		return signed_call(url, f"neotec_saas.saas_tenant.api.{method}", secret, payload, timeout=timeout)

	def bootstrap_payload(self):
		from neotec_saas.saas_hub.provisioning import plan_payload

		t = self.tenant
		return {
			"tenant_id": t.name,
			"company_name": t.company_name,
			"company_abbr": t.company_abbr,
			"company_name_ar": t.company_name_ar,
			"business_type": t.business_type,
			"business_description": t.business_description,
			"admin_email": t.admin_email,
			"admin_full_name": t.admin_full_name,
			"language": t.language or "en",
			"vat_number": t.vat_number,
			"cr_number": t.cr_number,
			"city": t.city,
			"plan": plan_payload(t),
		}

	# common steps ------------------------------------------------------
	def step_setup_company(self):
		res = self.call("bootstrap", self.bootstrap_payload(), timeout=90)
		self.note(res)
		return DONE

	def step_wait_setup(self):
		res = self.call("bootstrap_status", {"tenant_id": self.tenant.name}) or {}
		status = res.get("status")
		if status == "done":
			if res.get("site_url_hint") and not self.tenant.site_url:
				self.tenant.site_url = res["site_url_hint"]
			return DONE
		if status == "failed":
			raise Exception(res.get("error") or "Company setup failed on tenant site")
		self.note(res.get("message") or _("Setting up company, chart of accounts and ZATCA defaults..."))
		return WAIT

	def step_apply_plan(self):
		from neotec_saas.saas_hub.provisioning import plan_payload

		self.call("apply_plan", plan_payload(self.tenant))
		return DONE


class ManualProvisioner(Provisioner):
	steps = [("Operator links the site", "step_manual"), ("Set up company", "step_setup_company"), ("Wait for company setup", "step_wait_setup"), ("Apply plan", "step_apply_plan")]

	def step_manual(self):
		if self.tenant.site_url and self.tenant.get_password("tenant_secret", raise_exception=False):
			return DONE
		self.note(_("Create the site, install neotec_saas, run Claim from the site, then fill Site URL and Shared Secret here."))
		return WAIT
