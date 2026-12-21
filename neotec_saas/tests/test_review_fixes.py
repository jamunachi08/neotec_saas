"""Regression tests for the v1.0.2 review findings.

Run on a staging site that has ERPNext + neotec_saas:
    bench --site staging.local set-config allow_tests true
    bench --site staging.local run-tests --app neotec_saas --module neotec_saas.tests.test_review_fixes
"""

import frappe
from frappe.utils import add_days, nowdate

try:  # v16
	from frappe.tests import IntegrationTestCase as TestCase
except ImportError:  # v15
	from frappe.tests.utils import FrappeTestCase as TestCase

from neotec_saas.saas_hub.billing import engine, wallet


def _plan(name, monthly):
	if not frappe.db.exists("SaaS Plan", name):
		frappe.get_doc(
			{"doctype": "SaaS Plan", "plan_name": name, "monthly_price": monthly, "yearly_price": monthly * 10,
			 "trial_days": 0, "max_users": 3, "max_companies": 1}
		).insert(ignore_permissions=True)
	return name


def _customer(email):
	name = frappe.db.get_value("SaaS Customer", {"email": email}, "name")
	if name:
		return name
	return frappe.get_doc({"doctype": "SaaS Customer", "full_name": "Test", "email": email}).insert(ignore_permissions=True).name


def _subscription(customer, plan, status, period_end=None):
	return frappe.get_doc(
		{
			"doctype": "SaaS Subscription", "customer": customer, "plan": plan, "billing_cycle": "Monthly", "status": status,
			"current_period_start": add_days(nowdate(), -10), "current_period_end": period_end or add_days(nowdate(), 20),
		}
	).insert(ignore_permissions=True)


class TestBillingFixes(TestCase):
	def setUp(self):
		frappe.db.set_single_value("SaaS Settings", "platform_role", "Control Plane")
		self.small, self.big = _plan("Test Small", 100), _plan("Test Big", 300)
		self.cust = _customer("billing-test@example.com")

	def test_unpaid_cannot_change_plan(self):
		sub = _subscription(self.cust, self.small, "Past Due")
		with self.assertRaises(frappe.ValidationError):
			engine.change_plan(sub.name, self.small)
		with self.assertRaises(frappe.ValidationError):
			engine.change_plan(sub.name, self.big)

	def test_suspended_cannot_upgrade_for_free(self):
		sub = _subscription(self.cust, self.small, "Suspended", period_end=add_days(nowdate(), -5))
		with self.assertRaises(frappe.ValidationError):
			engine.change_plan(sub.name, self.big)

	def test_upgrade_invoice_does_not_reactivate(self):
		sub = _subscription(self.cust, self.small, "Active")
		res = engine.change_plan(sub.name, self.big)
		inv = frappe.get_doc("SaaS Invoice", res["invoice"])
		frappe.db.set_value("SaaS Subscription", sub.name, "status", "Past Due")
		engine.mark_paid(inv.name)
		self.assertEqual(frappe.db.get_value("SaaS Subscription", sub.name, "status"), "Past Due")

	def test_payment_booked_once_and_overpayment_to_wallet(self):
		sub = _subscription(self.cust, self.small, "Active")
		inv = engine.make_invoice(sub, purpose="Other", amount=50, description="test")
		pays = []
		for _ in range(2):
			pays.append(
				frappe.get_doc({"doctype": "SaaS Payment", "customer": self.cust, "purpose": "Invoice", "invoice": inv.name,
								"amount": inv.grand_total, "method": "Manual", "status": "Pending"}).insert(ignore_permissions=True)
			)
		before = wallet.balance(self.cust)
		engine.apply_payment(pays[0].name)
		engine.apply_payment(pays[0].name)  # duplicate webhook
		engine.apply_payment(pays[1].name)  # second gateway payment for the same invoice
		self.assertEqual(frappe.db.get_value("SaaS Invoice", inv.name, "status"), "Paid")
		self.assertAlmostEqual(wallet.balance(self.cust) - before, inv.grand_total, places=2)


class TestIsolationFixes(TestCase):
	"""Needs the site in Shared Pool role (fields are created on save)."""

	def setUp(self):
		s = frappe.get_single("SaaS Settings")
		s.platform_role = "Shared Pool"
		s.save()
		for tid, email in (("TEN-T1", "t1@example.com"), ("TEN-T2", "t2@example.com")):
			if not frappe.db.exists("User", email):
				u = frappe.get_doc({"doctype": "User", "email": email, "first_name": tid, "send_welcome_email": 0})
				u.nsaas_tenant = tid
				u.insert(ignore_permissions=True)
				u.add_roles("Sales Manager")
		frappe.cache.delete_value("nsaas_user_tenant")

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_client_tenant_value_ignored_and_by_name_overwrite_blocked(self):
		frappe.set_user("t2@example.com")
		c2 = frappe.get_doc({"doctype": "Customer Group", "customer_group_name": "T2 group", "parent_customer_group": "All Customer Groups"})
		c2.insert()
		frappe.set_user("t1@example.com")
		spoof = frappe.get_doc({"doctype": "Customer Group", "customer_group_name": "T1 spoof", "parent_customer_group": "All Customer Groups", "nsaas_tenant": "TEN-T2"})
		spoof.insert()
		self.assertEqual(frappe.db.get_value("Customer Group", spoof.name, "nsaas_tenant"), "TEN-T1")
		# craft a save of T2's record by name, claiming it belongs to T1
		doc = frappe.get_doc(frappe.get_doc("Customer Group", c2.name).as_dict())
		doc.nsaas_tenant = "TEN-T1"
		with self.assertRaises(frappe.PermissionError):
			doc.save()

	def test_user_cannot_clear_own_tenant(self):
		frappe.set_user("t1@example.com")
		u = frappe.get_doc("User", "t1@example.com")
		u.nsaas_tenant = ""
		with self.assertRaises(frappe.PermissionError):
			u.save()


class TestZatcaRetry(TestCase):
	def test_backoff_covers_24h(self):
		from neotec_saas.saas_fatoora.events import retry_delay_minutes

		elapsed, attempts = 0, 0
		while elapsed < 24 * 60:
			elapsed += max(retry_delay_minutes(attempts), 10)
			attempts += 1
		self.assertGreater(attempts, 20)
		self.assertLess(attempts, 100)
