"""Customer wallet: an immutable ledger of SaaS Wallet Transactions with a cached balance."""

import frappe
from frappe import _
from frappe.utils import flt, now_datetime


def _lock(customer: str) -> float:
	row = frappe.db.sql("select wallet_balance from `tabSaaS Customer` where name=%s for update", customer)
	if not row:
		frappe.throw(_("Customer {0} not found").format(customer))
	return flt(row[0][0])


def _post(customer, kind, amount, reference_doctype=None, reference_name=None, remarks=None):
	amount = flt(amount, 2)
	if amount <= 0:
		frappe.throw(_("Wallet amount must be positive"))
	balance = _lock(customer)
	new_balance = flt(balance + amount if kind == "Credit" else balance - amount, 2)
	if new_balance < 0:
		frappe.throw(_("Insufficient wallet balance"), title=_("Wallet"))
	tx = frappe.get_doc(
		{
			"doctype": "SaaS Wallet Transaction",
			"customer": customer,
			"transaction_type": kind,
			"amount": amount,
			"balance_after": new_balance,
			"posting_datetime": now_datetime(),
			"reference_doctype": reference_doctype,
			"reference_name": reference_name,
			"remarks": remarks,
		}
	)
	tx.flags.from_wallet_api = True
	tx.insert(ignore_permissions=True)
	frappe.db.set_value("SaaS Customer", customer, "wallet_balance", new_balance, update_modified=False)
	return tx


def credit(customer, amount, reference_doctype=None, reference_name=None, remarks=None):
	return _post(customer, "Credit", amount, reference_doctype, reference_name, remarks)


def debit(customer, amount, reference_doctype=None, reference_name=None, remarks=None):
	return _post(customer, "Debit", amount, reference_doctype, reference_name, remarks)


def balance(customer) -> float:
	return flt(frappe.db.get_value("SaaS Customer", customer, "wallet_balance"))
