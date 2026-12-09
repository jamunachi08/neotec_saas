"""v1.2.0 users, modules and access - run on a staging control plane:
    bench --site staging.local run-tests --app neotec_saas --module neotec_saas.tests.test_users_modules
"""

import frappe
from frappe.utils import add_days, nowdate

try:  # v16
	from frappe.tests import IntegrationTestCase as TestCase
except ImportError:  # v15
	from frappe.tests.utils import FrappeTestCase as TestCase

from neotec_saas.saas_hub import catalog
from neotec_saas.saas_hub.billing import engine


def _module(key, title, erp, core=0, price=0, deps=()):
	if not frappe.db.exists("SaaS App Module", key):
		d = frappe.get_doc({"doctype": "SaaS App Module", "module_key": key, "title": title, "is_core": core, "enabled": 1,
			"addon_monthly_price": price, "addon_yearly_price": price * 10, "trial_days": 14,
			"erp_modules": [{"module": m} for m in erp], "depends_on": [{"app_module": x} for x in deps]})
		d.flags.ignore_links = True
		d.insert(ignore_permissions=True)


class TestUsersModules(TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.local.nsaas_catalog = None
		_module("t_acc", "T Accounting", ["Accounts"], core=1)
		_module("t_stock", "T Stock", ["Stock"], deps=["t_acc"])
		_module("t_mfg", "T Manufacturing", ["Manufacturing"], price=100, deps=["t_stock"])
		if not frappe.db.exists("SaaS Plan", "T Seats"):
			frappe.get_doc({"doctype": "SaaS Plan", "plan_name": "T Seats", "monthly_price": 300, "yearly_price": 3000, "trial_days": 0,
				"max_users": 2, "extra_user_monthly_price": 50, "extra_user_yearly_price": 500, "allow_addon_modules": 1,
				"module_choice_at_signup": 1, "included_app_modules": [{"app_module": "t_acc"}, {"app_module": "t_stock"}]}).insert(ignore_permissions=True)
		cust = frappe.db.get_value("SaaS Customer", {"email": "seats@example.com"}, "name") or frappe.get_doc(
			{"doctype": "SaaS Customer", "full_name": "Seats", "email": "seats@example.com"}).insert(ignore_permissions=True).name
		cls.customer = cust

	def setUp(self):
		frappe.local.nsaas_catalog = None

	def _sub(self, status="Active"):
		sub = frappe.get_doc({"doctype": "SaaS Subscription", "customer": self.customer, "plan": "T Seats", "billing_cycle": "Monthly",
			"status": status, "current_period_start": add_days(nowdate(), -14), "current_period_end": add_days(nowdate(), 15)})
		catalog.set_modules(sub, catalog.select_modules(["t_stock"], catalog.catalog(), catalog.plan_info("T Seats")))
		sub.flags.nsaas_no_push = True
		return sub.insert(ignore_permissions=True)

	def test_default_two_users_and_totals(self):
		sub = self._sub()
		self.assertEqual(sub.total_users, 2)
		self.assertEqual({r.app_module for r in sub.app_modules}, {"t_acc", "t_stock"})

	def test_buy_users_prorated_then_active_after_payment(self):
		sub = self._sub()
		r = catalog.buy(sub, add_users=3)
		inv = frappe.get_doc("SaaS Invoice", r["invoice"])
		self.assertEqual(inv.purpose, "Add-on")
		self.assertTrue(0 < inv.net_total < 150)  # 3 x 50 prorated
		self.assertEqual(frappe.db.get_value("SaaS Subscription", sub.name, "extra_users"), 0)  # not before payment
		engine.mark_paid(inv.name, note="test")
		sub.reload()
		self.assertEqual((sub.extra_users, sub.total_users), (3, 5))

	def test_trial_changes_are_free_and_billed_on_first_invoice(self):
		sub = self._sub(status="Trial")
		r = catalog.buy(sub, add_users=1, add_modules=["t_mfg"])
		self.assertTrue(r.get("applied"))
		sub.reload()
		inv = engine.make_invoice(sub, period_start=nowdate())
		lines = {i.description.split(" (")[0]: i.amount for i in inv.items}
		self.assertIn("Extra users", lines)
		self.assertTrue(any(k.startswith("Module: T Manufacturing") for k in [i.description for i in inv.items]))

	def test_reduce_users_waits_for_renewal_and_checks_usage(self):
		sub = self._sub()
		sub.extra_users = 3
		sub.save(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError):
			catalog.schedule_changes(sub, users=0, used_users=4)
		catalog.schedule_changes(sub, users=1, used_users=3)
		sub.reload()
		self.assertEqual((sub.extra_users, sub.pending_users_set, sub.pending_extra_users), (3, 1, 1))
		catalog.on_period_renewed(sub)
		self.assertEqual(sub.extra_users, 1)

	def test_payload_blocks_unbought_modules(self):
		sub = self._sub()
		p = catalog.tenant_payload(sub, "T Seats")
		self.assertIn("Accounts", p["allowed_modules"])
		self.assertIn("Stock", p["allowed_modules"])
		self.assertNotIn("Manufacturing", p["allowed_modules"])

	def test_module_trial_once(self):
		sub = self._sub()
		catalog.start_trial(sub, "t_mfg")
		self.assertTrue(any(r.app_module == "t_mfg" and r.source == "Trial" for r in sub.app_modules))
		with self.assertRaises(frappe.ValidationError):
			catalog.start_trial(frappe.get_doc("SaaS Subscription", sub.name), "t_mfg")
