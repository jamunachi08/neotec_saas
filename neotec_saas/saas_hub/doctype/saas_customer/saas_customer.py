import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class SaaSCustomer(Document):
	def validate(self):
		self.email = (self.email or "").strip().lower()
		if not self.referral_code:
			alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
			import secrets

			for _attempt in range(10):
				code = "".join(secrets.choice(alphabet) for _ in range(8))
				if not frappe.db.exists("SaaS Customer", {"referral_code": code}):
					self.referral_code = code
					break


@frappe.whitelist()
def adjust_wallet(customer: str, amount: float, remarks: str):
	"""Back-office credit (positive) or debit (negative) of a customer's wallet."""
	frappe.only_for(("System Manager", "SaaS Admin"))
	from neotec_saas.saas_hub.billing import wallet

	amount = flt(amount, 2)
	if not amount:
		frappe.throw(_("Amount cannot be zero"))
	fn = wallet.credit if amount > 0 else wallet.debit
	tx = fn(customer, abs(amount), "SaaS Customer", customer, remarks or _("Manual adjustment by {0}").format(frappe.session.user))
	return tx.balance_after
