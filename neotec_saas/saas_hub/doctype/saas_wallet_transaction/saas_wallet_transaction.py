import frappe
from frappe import _
from frappe.model.document import Document


class SaaSWalletTransaction(Document):
	def before_insert(self):
		if not self.flags.from_wallet_api:
			frappe.throw(_("Use the wallet API (or 'Adjust Wallet' on the customer) to post wallet transactions."))

	def on_update(self):
		if not self.is_new() and not self.flags.from_wallet_api:
			frappe.throw(_("Wallet transactions are immutable"))

	def on_trash(self):
		frappe.throw(_("Wallet transactions cannot be deleted"))
