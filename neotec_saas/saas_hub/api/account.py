"""Customer self-service: dashboard, open ERP (SSO), pay, top up, change plan, cancel."""

import frappe
from frappe import _
from frappe.utils import flt

from neotec_saas.utils.hmac_auth import make_sso_token
from .signup import current_customer


def _own(doctype, name, cust):
	if frappe.db.get_value(doctype, name, "customer") != cust.name:
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	return frappe.get_doc(doctype, name)


@frappe.whitelist()
def dashboard():
	cust = current_customer()
	tenants = frappe.get_all(
		"SaaS Tenant",
		filters={"customer": cust.name, "status": ["!=", "Archived"]},
		fields=["name", "company_name", "subdomain", "status", "site_url", "plan", "subscription", "tenancy_mode", "last_error", "usage_users", "usage_storage_mb"],
		order_by="creation desc",
	)
	for t in tenants:
		if t.subscription:
			t["sub"] = frappe.db.get_value(
				"SaaS Subscription", t.subscription,
				["name", "status", "billing_cycle", "trial_end", "current_period_end", "next_billing_date", "auto_renew", "pending_plan", "price"],
				as_dict=True,
			)
		if t.status in ("Pending", "Provisioning", "Failed"):
			t["steps"] = frappe.get_all(
				"SaaS Provision Step", filters={"parent": t.name, "parenttype": "SaaS Tenant"},
				fields=["step", "status", "message"], order_by="idx asc",
			)
	invoices = frappe.get_all(
		"SaaS Invoice",
		filters={"customer": cust.name, "status": ["!=", "Draft"]},
		fields=["name", "purpose", "posting_date", "due_date", "grand_total", "vat_amount", "status", "currency", "tenant"],
		order_by="creation desc",
		limit=30,
	)
	wallet_tx = frappe.get_all(
		"SaaS Wallet Transaction", filters={"customer": cust.name},
		fields=["transaction_type", "amount", "balance_after", "posting_datetime", "remarks"],
		order_by="creation desc", limit=15,
	)
	gateways = frappe.get_all(
		"SaaS Payment Gateway", filters={"enabled": 1},
		fields=["name", "provider", "display_name", "display_name_ar", "bank_details"], order_by="priority asc",
	)
	for g in gateways:
		if g.provider != "Bank Transfer":
			g.pop("bank_details", None)
	from .signup import plans as public_plans

	return {
		"customer": {k: cust.get(k) for k in ("name", "full_name", "email", "mobile", "company_name", "vat_number", "language", "wallet_balance")},
		"tenants": tenants,
		"invoices": invoices,
		"wallet": wallet_tx,
		"gateways": gateways,
		"plans": public_plans()["plans"],
	}


def sso_url(tenant, email) -> str:
	if tenant.tenancy_mode == "Shared Database":
		pool = frappe.get_doc("SaaS Pool Site", tenant.pool_site)
		base, secret = pool.site_url, pool.get_password("api_secret")
	else:
		base, secret = tenant.site_url, tenant.get_password("tenant_secret")
	token = make_sso_token(secret, email)
	return f"{base.rstrip('/')}/api/method/neotec_saas.saas_tenant.api.sso?token={token}"


@frappe.whitelist(methods=["POST"])
def open_erp(tenant: str):
	cust = current_customer()
	t = _own("SaaS Tenant", tenant, cust)
	if t.status not in ("Active", "Suspended"):
		frappe.throw(_("Your ERP is not ready yet"))
	return {"url": sso_url(t, t.admin_email or cust.email)}


@frappe.whitelist()
def provision_status(tenant: str):
	cust = current_customer()
	t = _own("SaaS Tenant", tenant, cust)
	return {
		"status": t.status,
		"site_url": t.site_url,
		"last_error": t.last_error,
		"steps": [{"step": s.step, "status": s.status, "message": s.message} for s in t.steps],
	}


@frappe.whitelist(methods=["POST"])
def pay_invoice(invoice: str, gateway: str | None = None, use_wallet: int = 0):
	cust = current_customer()
	inv = _own("SaaS Invoice", invoice, cust)
	if inv.status == "Paid":
		return {"paid": True}
	from neotec_saas.saas_hub.billing import engine

	if int(use_wallet):
		engine.pay_from_wallet(inv.name)
		return {"paid": True}
	if not gateway:
		frappe.throw(_("Choose a payment method"))
	return engine.start_payment(cust.name, inv.outstanding_amount or inv.grand_total, gateway, invoice=inv.name)


@frappe.whitelist(methods=["POST"])
def topup(amount: float, gateway: str):
	cust = current_customer()
	amount = flt(amount, 2)
	if amount < 10 or amount > 100000:
		frappe.throw(_("Top-up amount must be between 10 and 100,000"))
	from neotec_saas.saas_hub.billing import engine

	return engine.start_payment(cust.name, amount, gateway, purpose="Wallet Top-up")


@frappe.whitelist(methods=["POST"])
def change_plan(subscription: str, plan: str, billing_cycle: str | None = None):
	cust = current_customer()
	sub = _own("SaaS Subscription", subscription, cust)
	p = frappe.get_doc("SaaS Plan", plan)
	if not (p.enabled and p.is_public):
		frappe.throw(_("Plan not available"))
	tenant_mode = frappe.db.get_value("SaaS Tenant", sub.tenant, "tenancy_mode")
	if p.tenancy_modes not in ("Both", tenant_mode):
		frappe.throw(_("This plan is not available for your hosting type"))
	from neotec_saas.saas_hub.billing import engine

	return engine.change_plan(sub.name, plan, billing_cycle)


@frappe.whitelist(methods=["POST"])
def set_auto_renew(subscription: str, auto_renew: int):
	cust = current_customer()
	sub = _own("SaaS Subscription", subscription, cust)
	sub.auto_renew = 1 if int(auto_renew) else 0
	sub.save(ignore_permissions=True)
	return {"auto_renew": sub.auto_renew}


@frappe.whitelist(methods=["POST"])
def update_profile(full_name: str | None = None, mobile: str | None = None, company_name: str | None = None, vat_number: str | None = None, cr_number: str | None = None, language: str | None = None):
	cust = current_customer()
	for k, v in dict(full_name=full_name, mobile=mobile, company_name=company_name, vat_number=vat_number, cr_number=cr_number).items():
		if v is not None:
			cust.set(k, v.strip() if isinstance(v, str) else v)
	if language in ("en", "ar"):
		cust.language = language
		frappe.db.set_value("User", cust.user or cust.email, "language", language)
	cust.save(ignore_permissions=True)
	return {"ok": True}


@frappe.whitelist()
def invoice_print(invoice: str):
	cust = current_customer()
	inv = _own("SaaS Invoice", invoice, cust)
	s = frappe.get_cached_doc("SaaS Settings")
	from neotec_saas.fatoora.utils import qr_image

	return frappe.render_template(
		"templates/includes/saas_invoice.html",
		{"inv": inv, "s": s, "cust": cust, "qr": qr_image(inv.qr_code) if inv.qr_code else ""},
	)
