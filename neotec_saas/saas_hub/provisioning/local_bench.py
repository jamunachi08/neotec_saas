"""Dedicated-database provisioning on a self-hosted bench (same server as the control plane).

Requirements: DNS multitenancy (`bench config dns_multitenant on`), a wildcard
DNS record and wildcard TLS / nginx config for <subdomain><site suffix>.
"""

import json
import os
import subprocess

import frappe
from frappe import _

from .base import DONE, Provisioner

TIMEOUT = 1800


class LocalBenchProvisioner(Provisioner):
	steps = [
		("Create site with bench", "step_new_site"),
		("Link site to control plane", "step_claim"),
		("Protect shared secret", "step_seal"),
		("Set up company", "step_setup_local"),
		("Apply plan", "step_apply_plan_local"),
		("Reload web server", "step_nginx"),
	]

	def bench(self, *args, timeout=TIMEOUT):
		path = self.settings.bench_path or "/home/frappe/frappe-bench"
		exe = os.path.join(os.path.dirname(os.path.dirname(path)), ".local", "bin", "bench")
		exe = exe if os.path.exists(exe) else "bench"
		proc = subprocess.run([exe, *args], cwd=path, capture_output=True, text=True, timeout=timeout)
		if proc.returncode != 0:
			raise Exception(f"bench {' '.join(a for a in args if 'password' not in a.lower())[:200]} failed: {(proc.stderr or proc.stdout)[-1500:]}")
		return proc.stdout

	def site(self):
		return f"{self.tenant.subdomain}{self.settings.local_site_suffix or ''}"

	def step_new_site(self):
		t, s = self.tenant, self.settings
		site = self.site()
		if os.path.exists(os.path.join(s.bench_path, "sites", site)):
			t.site_name = site
			return DONE
		admin_pw = frappe.generate_hash(length=20)
		t.admin_password = admin_pw
		apps = [a.strip() for a in (frappe.db.get_value("SaaS Plan", t.plan, "apps") or "erpnext,neotec_saas").split(",") if a.strip() and a.strip() != "frappe"]
		args = ["new-site", site, "--admin-password", admin_pw, "--db-root-password", s.get_password("db_root_password")]
		for app in apps:
			args += ["--install-app", app]
		self.bench(*args)
		t.site_name = site
		t.site_url = f"{s.local_scheme or 'https'}://{site}"
		return DONE

	def _execute(self, method, **kwargs):
		return self.bench("--site", self.site(), "execute", method, "--kwargs", json.dumps(kwargs, default=str))

	def step_claim(self):
		from neotec_saas.saas_hub.provisioning import account_url, control_plane_url

		secret = self.tenant.get_password("tenant_secret", raise_exception=False) or frappe.generate_hash(length=48)
		self.tenant.tenant_secret = secret
		self._execute(
			"neotec_saas.saas_tenant.api.claim",
			secret=secret, control_plane_url=control_plane_url(), tenant_id=self.tenant.name, account_url=account_url(),
		)
		return DONE

	def step_seal(self):
		self.bench("--site", self.site(), "set-config", "neotec_saas_secret", self.tenant.get_password("tenant_secret"))
		self._execute("neotec_saas.saas_tenant.api.seal_secret_local")
		return DONE

	def step_setup_local(self):
		self._execute("neotec_saas.saas_tenant.setup_company.run_bootstrap", payload=self.bootstrap_payload())
		return DONE

	def step_apply_plan_local(self):
		from neotec_saas.saas_hub.provisioning import plan_payload

		self._execute("neotec_saas.saas_tenant.api.apply_plan_local", payload=plan_payload(self.tenant))
		return DONE

	def step_nginx(self):
		try:
			self.bench("setup", "nginx", "--yes", timeout=120)
		except Exception as exc:
			self.note(_("nginx not regenerated ({0}). With a wildcard server block this is not required.").format(str(exc)[:200]))
			return "skipped"
		return DONE
