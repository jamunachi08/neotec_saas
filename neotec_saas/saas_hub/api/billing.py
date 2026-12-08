"""Gateway return + webhook endpoints. Both re-verify with the provider; bodies are not trusted."""

import frappe
from frappe.rate_limiter import rate_limit


def _redirect(url):
	frappe.local.response["type"] = "redirect"
	frappe.local.response["location"] = url


@frappe.whitelist(allow_guest=True)
@rate_limit(limit=60, seconds=600)
def payment_return(payment: str, **kwargs):
	from neotec_saas.saas_hub.billing.engine import verify_payment

	payment = (payment or "").split("?")[0]  # HyperPay appends ?id=... to the return URL
	status = "Pending"
	if frappe.db.exists("SaaS Payment", payment):
		try:
			status = verify_payment(payment)
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Payment return verify failed {payment}")
	_redirect(f"/cloud?payment={payment}&status={status}")


@frappe.whitelist(allow_guest=True)
@rate_limit(limit=120, seconds=600)
def payment_webhook(payment: str, **kwargs):
	from neotec_saas.saas_hub.billing.engine import verify_payment

	payment = (payment or "").split("?")[0]
	if not frappe.db.exists("SaaS Payment", payment):
		return {"ok": False}
	try:
		status = verify_payment(payment)
		frappe.db.commit()
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title=f"Payment webhook verify failed {payment}")
		status = "Error"
	return {"ok": True, "status": status}
