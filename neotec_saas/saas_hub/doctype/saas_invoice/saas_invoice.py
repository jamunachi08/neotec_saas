import frappe
from frappe import _
from frappe.model.document import Document


class SaaSInvoice(Document):
	def validate(self):
		from neotec_saas.saas_hub.billing.engine import compute_invoice

		if not self.items:
			frappe.throw(_("Add at least one item"))
		if self.status == "Paid" and not self.is_new():
			before = self.get_doc_before_save()
			if before and before.status == "Paid" and before.grand_total != self.grand_total:
				frappe.throw(_("A paid invoice cannot be changed"))
		compute_invoice(self)

	def on_trash(self):
		if self.status == "Paid":
			frappe.throw(_("Paid invoices cannot be deleted. Issue a credit instead."))


@frappe.whitelist()
def mark_paid_manually(invoice: str, reference: str | None = None):
	"""Back-office: record an offline payment (bank transfer received, cash, cheque)."""
	frappe.only_for(("System Manager", "SaaS Admin"))
	from neotec_saas.saas_hub.billing.engine import mark_paid

	inv = frappe.get_doc("SaaS Invoice", invoice)
	pay = frappe.get_doc(
		{
			"doctype": "SaaS Payment",
			"customer": inv.customer,
			"purpose": "Invoice",
			"invoice": inv.name,
			"amount": inv.outstanding_amount or inv.grand_total,
			"method": "Manual",
			"status": "Paid",
			"processed": 1,
			"gateway_reference": reference,
			"paid_on": frappe.utils.now_datetime(),
		}
	).insert(ignore_permissions=True)
	mark_paid(inv.name, payment=pay.name)
	return pay.name
