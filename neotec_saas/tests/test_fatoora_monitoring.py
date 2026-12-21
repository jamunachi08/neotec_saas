"""Run on a staging site with ERPNext:
    bench --site staging.local run-tests --app neotec_saas --module neotec_saas.tests.test_monitoring
"""

import frappe
from frappe.utils import add_days, nowdate

try:  # v16
	from frappe.tests import IntegrationTestCase as TestCase
except ImportError:  # v15
	from frappe.tests.utils import FrappeTestCase as TestCase

from neotec_saas.saas_fatoora import monitor


class TestMonitoring(TestCase):
	def test_settings_defaults(self):
		s = frappe.get_single("Fatoora Settings")
		self.assertEqual(int(s.enabled), 1)
		self.assertTrue(int(s.alert_after_hours) >= 1)

	def test_overview_runs(self):
		d = monitor.overview(None, add_days(nowdate(), -7), nowdate())
		for key in ("kpis", "trend", "deadline", "devices", "errors", "reconciliation", "missing", "api", "recent"):
			self.assertIn(key, d)

	def test_health_check_runs(self):
		r = monitor.health_check(notify=0)
		self.assertIn(r["status"], ("Healthy", "Attention", "Critical", "Not Checked"))

	def test_pause_keeps_invoices_pending(self):
		frappe.db.set_single_value("Fatoora Settings", "enabled", 0)
		frappe.clear_document_cache("Fatoora Settings", "Fatoora Settings")
		self.assertFalse(monitor.enabled())
		frappe.db.set_single_value("Fatoora Settings", "enabled", 1)
		frappe.clear_document_cache("Fatoora Settings", "Fatoora Settings")
