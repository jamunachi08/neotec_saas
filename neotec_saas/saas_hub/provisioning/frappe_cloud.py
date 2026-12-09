"""Dedicated-database provisioning on Frappe Cloud via its REST API (press.api.*)."""

import json
import re

import frappe
import requests
from frappe import _

from .base import DONE, WAIT, Provisioner

TIMEOUT = 60


class FrappeCloudProvisioner(Provisioner):
	steps = [
		("Create site on Frappe Cloud", "step_fc_create"),
		("Wait for site to be active", "step_fc_wait"),
		("Link site to control plane", "step_fc_claim"),
		("Protect shared secret", "step_fc_seal"),
		("Set up company", "step_setup_company"),
		("Wait for company setup", "step_wait_setup"),
		("Apply plan", "step_apply_plan"),
		("Custom domain", "step_fc_domain"),
	]

	# ------------------------------------------------------------- API
	def fc(self, method_field, payload):
		s = self.settings
		secret = s.get_password("fc_api_secret", raise_exception=False)
		if not (s.fc_api_key and secret):
			raise Exception(_("Frappe Cloud API key/secret not set in SaaS Settings"))
		headers = {"Authorization": f"Token {s.fc_api_key}:{secret}", "Accept": "application/json"}
		if s.fc_team:
			headers["X-Press-Team"] = s.fc_team
		method = s.get(method_field)
		r = requests.post(f"{(s.fc_base_url or 'https://frappecloud.com').rstrip('/')}/api/method/{method}", json=payload, headers=headers, timeout=TIMEOUT)
		try:
			data = r.json()
		except ValueError:
			data = {"raw": r.text[:1000]}
		if r.status_code != 200:
			raise Exception(f"Frappe Cloud {method} failed ({r.status_code}): {str(data)[:900]}")
		return data.get("message")

	# ------------------------------------------------------------- steps
	def step_fc_create(self):
		if self.tenant.site_name:
			return DONE
		s, t = self.settings, self.tenant
		apps = [a.strip() for a in (frappe_plan_apps(t.plan) or "frappe,erpnext,neotec_saas").split(",") if a.strip()]
		if "frappe" not in apps:
			apps.insert(0, "frappe")
		site = {"name": t.subdomain, "apps": apps, "group": s.fc_release_group}
		if s.fc_cluster:
			site["cluster"] = s.fc_cluster
		if s.fc_site_plan:
			site["plan"] = s.fc_site_plan
		res = self.fc("fc_method_new", {"site": site}) or {}
		t.site_name = res.get("site") or res.get("name") or f"{t.subdomain}.frappe.cloud"
		t.remote_job = res.get("job")
		t.site_url = f"https://{t.site_name}"
		self.note(_("Site {0} requested").format(t.site_name))
		return DONE

	def step_fc_wait(self):
		res = self.fc("fc_method_get", {"name": self.tenant.site_name}) or {}
		status = res.get("status")
		self.note(_("Frappe Cloud status: {0}").format(status))
		if status == "Active":
			return DONE
		if status in ("Broken", "Archived", "Suspended"):
			raise Exception(f"Site is {status} on Frappe Cloud")
		return WAIT

	def step_fc_claim(self):
		res = self.fc("fc_method_login", {"name": self.tenant.site_name})
		sid = res.get("sid") if isinstance(res, dict) else res
		if not sid:
			raise Exception(f"Could not obtain an Administrator session from Frappe Cloud: {res}")
		claim_site(self.tenant, sid=sid)
		return DONE

	def step_fc_seal(self):
		"""Move the shared secret into site_config (not readable from the customer's desk)."""
		key = f"nsaas_seal_tries:{self.tenant.name}"
		tries = int(frappe.cache.get_value(key) or 0)
		if tries == 0:
			try:
				self.fc("fc_method_update_config", {
					"name": self.tenant.site_name,
					"config": json.dumps([{"key": "neotec_saas_secret", "value": self.tenant.get_password("tenant_secret"), "type": "String"}]),
				})
			except Exception as exc:
				self.note(_("Could not write site config ({0}); the secret stays in the database").format(str(exc)[:200]))
				return "skipped"
		frappe.cache.set_value(key, tries + 1, expires_in_sec=3600)
		res = self.call("seal_secret") or {}
		if res.get("sealed"):
			frappe.cache.delete_value(key)
			return DONE
		if tries >= 10:
			self.note(_("Site config not applied yet; the secret stays in the database"))
			return "skipped"
		return WAIT

	def set_active(self, active: bool):
		if not self.settings.fc_deactivate_on_suspend or not self.tenant.site_name:
			return
		self.fc("fc_method_activate" if active else "fc_method_deactivate", {"name": self.tenant.site_name})

	def step_fc_domain(self):
		suffix = (self.settings.fc_custom_domain_suffix or "").strip(". ")
		if not suffix:
			return "skipped"
		domain = f"{self.tenant.subdomain}.{suffix}"
		self.fc("fc_method_add_domain", {"name": self.tenant.site_name, "domain": domain})
		self.note(_("Domain {0} added - Frappe Cloud verifies DNS and issues TLS automatically").format(domain))
		return DONE


def frappe_plan_apps(plan):
	import frappe

	return frappe.db.get_value("SaaS Plan", plan, "apps") if plan else None


def claim_site(tenant, sid=None, admin_password=None):
	"""Store the shared secret on the new site (as Administrator)."""
	import frappe

	from neotec_saas.saas_hub.provisioning import account_url, control_plane_url

	secret = tenant.get_password("tenant_secret", raise_exception=False)
	if not secret:
		secret = frappe.generate_hash(length=48)
		tenant.tenant_secret = secret
	sess = requests.Session()
	if sid:
		sess.cookies.set("sid", sid)
	elif admin_password:
		r = sess.post(f"{tenant.site_url}/api/method/login", data={"usr": "Administrator", "pwd": admin_password}, timeout=TIMEOUT)
		if r.status_code != 200:
			raise Exception(f"Administrator login failed on {tenant.site_url}")
	# session-cookie POSTs need the CSRF token that desk embeds in /app
	headers = {}
	page = sess.get(f"{tenant.site_url}/app", timeout=TIMEOUT)
	m = re.search(r'csrf_token\s*[:=]\s*["\']([A-Za-z0-9]+)["\']', page.text or "")
	if m:
		headers["X-Frappe-CSRF-Token"] = m.group(1)
	r = sess.post(
		f"{tenant.site_url}/api/method/neotec_saas.saas_tenant.api.claim",
		json={"secret": secret, "control_plane_url": control_plane_url(), "tenant_id": tenant.name, "account_url": account_url()},
		headers=headers,
		timeout=TIMEOUT,
	)
	if r.status_code != 200:
		raise Exception(f"Claim failed on {tenant.site_url} ({r.status_code}): {r.text[:600]}")
