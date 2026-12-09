"""Customer self-service: dashboard, open ERP (SSO), pay, top up, change plan, cancel."""

import frappe
from frappe import _
from frappe.utils import cint, flt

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
		fields=["name", "company_name", "subdomain", "status", "site_url", "plan", "subscription", "tenancy_mode", "last_error", "usage_users", "usage_storage_mb", "ai_credits_used", "ai_extra_credits", "ai_period"],
		order_by="creation desc",
	)
	for t in tenants:
		if t.subscription:
			t["sub"] = frappe.db.get_value(
				"SaaS Subscription", t.subscription,
				["name", "status", "billing_cycle", "trial_end", "current_period_end", "next_billing_date", "auto_renew", "pending_plan", "price", "trial_extended"],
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
		fields=["name", "purpose", "posting_date", "due_date", "grand_total", "vat_amount", "status", "currency", "tenant", "target_plan"],
		order_by="creation desc",
		limit=30,
	)
	from neotec_saas.saas_hub.billing.engine import allowed_gateways

	for i in invoices:
		i["gateways"] = allowed_gateways(i.target_plan) if i.status in ("Unpaid", "Overdue") else []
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
	from neotec_saas.neotec_ai.gateway import credit_status

	for t in tenants:
		t["ai"] = credit_status(t.name) if t.status in ("Active", "Suspended") else None
	st = frappe.get_cached_doc("SaaS Settings")
	base = (st.portal_base_url or frappe.utils.get_url()).rstrip("/")
	return {
		"referral": {
			"enabled": cint(st.referral_enabled), "code": cust.referral_code, "link": f"{base}/signup?ref={cust.referral_code}",
			"bonus_days": cint(st.referral_bonus_days), "reward": flt(st.referral_reward_amount),
			"count": frappe.db.count("SaaS Customer", {"referred_by": cust.name}),
		},
		"trial_extension_days": cint(st.trial_extension_days),
		"ai_pack": {"credits": cint(st.ai_pack_credits), "price": flt(st.ai_pack_price)},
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


@frappe.whitelist(methods=["POST"])
def extend_trial(subscription: str):
	cust = current_customer()
	sub = _own("SaaS Subscription", subscription, cust)
	days = cint(frappe.db.get_single_value("SaaS Settings", "trial_extension_days"))
	if not days:
		frappe.throw(_("Trial extension is not available"))
	if sub.status != "Trial" or cint(sub.trial_extended):
		frappe.throw(_("Your trial can be extended once"))
	from neotec_saas.saas_hub.billing.engine import extend_subscription

	sub = extend_subscription(sub, days, _("Extended by customer"), by_customer=True)
	return {"trial_end": str(sub.trial_end)}


@frappe.whitelist(methods=["POST"])
def buy_ai_credits(tenant: str, packs: int = 1, use_wallet: int = 1, gateway: str | None = None):
	cust = current_customer()
	t = _own("SaaS Tenant", tenant, cust)
	packs = max(1, min(cint(packs), 50))
	st = frappe.get_cached_doc("SaaS Settings")
	from neotec_saas.saas_hub.billing import engine

	inv = frappe.get_doc(
		{
			"doctype": "SaaS Invoice", "customer": cust.name, "tenant": t.name, "purpose": "AI Credits",
			"ai_credits": packs * cint(st.ai_pack_credits), "posting_date": frappe.utils.nowdate(), "due_date": frappe.utils.nowdate(),
			"items": [{"description": _("Neotec AI credits: {0}").format(packs * cint(st.ai_pack_credits)), "qty": packs, "rate": flt(st.ai_pack_price)}],
		}
	).insert(ignore_permissions=True)
	if cint(use_wallet):
		engine.pay_from_wallet(inv.name)
		return {"paid": True, "invoice": inv.name}
	if not gateway:
		return {"invoice": inv.name, "amount": inv.grand_total}
	return engine.start_payment(cust.name, inv.grand_total, gateway, invoice=inv.name)
