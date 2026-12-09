"""Shared-database provisioning: the tenant becomes a Company inside a pool site."""

import frappe
from frappe import _

from .base import DONE, Provisioner


class SharedPoolProvisioner(Provisioner):
	steps = [
		("Choose pool site", "step_choose_pool"),
		("Create company in pool", "step_create_company"),
		("Wait for company setup", "step_wait_setup"),
		("Apply plan", "step_apply_plan"),
	]

	def step_choose_pool(self):
		if self.tenant.pool_site:
			return DONE
		pools = frappe.get_all(
			"SaaS Pool Site", filters={"enabled": 1}, fields=["name", "max_tenants", "tenant_count", "site_url"], order_by="tenant_count asc"
		)
		# one login can belong to only one tenant per pool: skip pools where this customer already has a company
		used = set(
			frappe.get_all(
				"SaaS Tenant",
				filters={"customer": self.tenant.customer, "tenancy_mode": "Shared Database", "name": ["!=", self.tenant.name], "status": ["!=", "Archived"]},
				pluck="pool_site",
			)
		)
		pool = next((p for p in pools if p.name not in used and (not p.max_tenants or (p.tenant_count or 0) < p.max_tenants)), None)
		if not pool and used:
			raise Exception(_("You already have a company on every shared pool. Choose dedicated hosting for this company, or ask us to add a pool."))
		if not pool:
			raise Exception(_("No shared pool site has capacity. Add a SaaS Pool Site."))
		self.tenant.pool_site = pool.name
		self.tenant.site_url = pool.site_url
		self.tenant.site_name = pool.name
		frappe.db.set_value("SaaS Pool Site", pool.name, "tenant_count", (pool.tenant_count or 0) + 1)
		return DONE

	def step_create_company(self):
		res = self.call("provision_company", self.bootstrap_payload(), timeout=90)
		self.note(res)
		return DONE
