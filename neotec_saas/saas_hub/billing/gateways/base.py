import frappe
from frappe.utils import get_url


class Gateway:
	"""Adapter interface. Every provider must implement create_checkout and fetch_status."""

	def __init__(self, gw_doc):
		self.doc = gw_doc
		self.secret = gw_doc.get_password("secret_key", raise_exception=False) or ""

	# URLs ---------------------------------------------------------------
	@staticmethod
	def base_url() -> str:
		url = frappe.db.get_single_value("SaaS Settings", "portal_base_url")
		return (url or get_url()).rstrip("/")

	def return_url(self, payment) -> str:
		return f"{self.base_url()}/api/method/neotec_saas.saas_hub.api.billing.payment_return?payment={payment.name}"

	def webhook_url(self, payment) -> str:
		return f"{self.base_url()}/api/method/neotec_saas.saas_hub.api.billing.payment_webhook?payment={payment.name}"

	# Interface ------------------------------------------------------------
	def create_checkout(self, payment, customer) -> str:
		"""Create the provider-side payment and return the URL to redirect the payer to.
		Must store provider reference in payment.gateway_reference."""
		raise NotImplementedError

	def fetch_status(self, payment) -> tuple:
		"""Ask the provider for the truth. Returns (status, paid_amount, raw) where status in
		Paid / Pending / Failed."""
		raise NotImplementedError
