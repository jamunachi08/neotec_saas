"""Subscription billing: invoices, VAT, coupons, payments, renewals, dunning."""

import json

import frappe
from frappe import _
from frappe.utils import add_days, add_months, add_years, cint, flt, getdate, now_datetime, nowdate

from neotec_saas.fatoora.zatca.qr import phase1_qr
from . import wallet

PAID_OK = ("Paid",)


def settings():
	return frappe.get_cached_doc("SaaS Settings")


# ------------------------------------------------------------------ pricing
def plan_price(plan: str, cycle: str) -> float:
	p = frappe.get_cached_doc("SaaS Plan", plan)
	if p.is_free:
		return 0.0
	return flt(p.yearly_price if cycle == "Yearly" else p.monthly_price)


def period_end(start, cycle):
	start = getdate(start)
	return add_days(add_years(start, 1) if cycle == "Yearly" else add_months(start, 1), -1)


def coupon_discount(coupon: str | None, plan: str | None, net: float, first_invoice: bool) -> float:
	if not coupon:
		return 0.0
	c = frappe.db.get_value("SaaS Coupon", coupon, "*", as_dict=True)
	today = getdate(nowdate())
	if (
		not c
		or not c.enabled
		or (c.valid_from and getdate(c.valid_from) > today)
		or (c.valid_till and getdate(c.valid_till) < today)
		or (c.max_redemptions and cint(c.redemptions) >= cint(c.max_redemptions))
		or (c.applies_to_plan and plan and c.applies_to_plan != plan)
		or (c.first_invoice_only and not first_invoice)
	):
		return 0.0
	if c.discount_type == "Percentage":
		return flt(net * flt(c.discount_value) / 100, 2)
	return min(flt(c.discount_value, 2), net)


def compute_invoice(inv):
	"""Fill totals on a SaaS Invoice doc (called from its validate)."""
	s = settings()
	net = 0.0
	for it in inv.items:
		it.amount = flt(flt(it.qty or 1) * flt(it.rate), 2)
		net += it.amount
	inv.currency = inv.currency or s.currency or "SAR"
	first = not frappe.db.exists("SaaS Invoice", {"subscription": inv.subscription, "status": "Paid", "name": ["!=", inv.name or ""]}) if inv.subscription else True
	inv.discount_amount = coupon_discount(inv.coupon, inv.target_plan, net, first) if inv.purpose != "Wallet Top-up" else 0
	taxable = flt(net - flt(inv.discount_amount), 2)
	rate = 0 if inv.purpose == "Wallet Top-up" else flt(s.vat_rate)
	inv.vat_rate = rate
	if cint(s.prices_include_vat) and rate:
		inv.vat_amount = flt(taxable * rate / (100 + rate), 2)
		inv.net_total = flt(taxable - inv.vat_amount, 2)
		inv.grand_total = taxable
	else:
		inv.net_total = taxable
		inv.vat_amount = flt(taxable * rate / 100, 2)
		inv.grand_total = flt(taxable + inv.vat_amount, 2)
	inv.outstanding_amount = flt(inv.grand_total - flt(inv.paid_amount), 2)
	if s.seller_vat_number:
		ts = f"{inv.posting_date or nowdate()}T{now_datetime().strftime('%H:%M:%S')}"
		inv.qr_code = phase1_qr(
			s.seller_name or s.brand_name or "Seller", s.seller_vat_number, ts, f"{inv.grand_total:.2f}", f"{inv.vat_amount:.2f}"
		)


def make_invoice(subscription, purpose="Subscription", period_start=None, target_plan=None, amount=None, description=None, cycle=None):
	sub = frappe.get_doc("SaaS Subscription", subscription) if isinstance(subscription, str) else subscription
	cycle = cycle or sub.billing_cycle
	plan = target_plan or sub.pending_plan or sub.plan
	start = getdate(period_start or nowdate())
	end = period_end(start, cycle)
	if purpose == "Subscription":
		existing = frappe.db.get_value(
			"SaaS Invoice", {"subscription": sub.name, "period_start": start, "status": ["!=", "Cancelled"]}, "name"
		)
		if existing:
			return frappe.get_doc("SaaS Invoice", existing)
	rate = flt(amount) if amount is not None else plan_price(plan, cycle)
	plan_doc = frappe.get_cached_doc("SaaS Plan", plan)
	inv = frappe.get_doc(
		{
			"doctype": "SaaS Invoice",
			"customer": sub.customer,
			"subscription": sub.name,
			"tenant": sub.tenant,
			"purpose": purpose,
			"target_plan": plan,
			"coupon": sub.coupon,
			"posting_date": nowdate(),
			"due_date": add_days(nowdate(), 3) if purpose != "Subscription" else max(getdate(nowdate()), start),
			"period_start": start if purpose == "Subscription" else None,
			"period_end": end if purpose == "Subscription" else None,
			"currency": plan_doc.currency or "SAR",
			"items": [
				{
					"description": description or _("{0} plan - {1} ({2} to {3})").format(plan_doc.plan_name, _(cycle), start, end),
					"qty": 1,
					"rate": rate,
				}
			],
		}
	)
	inv.insert(ignore_permissions=True)
	if flt(inv.grand_total) <= 0:
		mark_paid(inv.name, note="Zero amount")
		inv.reload()
	return inv


# ------------------------------------------------------------------ payments
def start_payment(customer: str, amount: float, gateway: str, invoice: str | None = None, purpose="Invoice") -> dict:
	from .gateways.providers import get_adapter

	cust = frappe.get_doc("SaaS Customer", customer)
	adapter = get_adapter(gateway)
	pay = frappe.get_doc(
		{
			"doctype": "SaaS Payment",
			"customer": customer,
			"purpose": purpose,
			"invoice": invoice,
			"amount": flt(amount, 2),
			"currency": settings().currency or "SAR",
			"method": "Gateway",
			"gateway": gateway,
			"status": "Initiated",
		}
	).insert(ignore_permissions=True)
	url = adapter.create_checkout(pay, cust)
	pay.checkout_url = url
	pay.status = pay.status if pay.status != "Initiated" else "Pending"
	pay.save(ignore_permissions=True)
	return {"payment": pay.name, "redirect": url}


def verify_payment(payment_name: str) -> str:
	"""Ask the gateway for the truth and apply the payment once. Returns status."""
	from .gateways.providers import get_adapter

	pay = frappe.get_doc("SaaS Payment", payment_name)
	if pay.processed:
		return pay.status
	if not pay.gateway:
		return pay.status
	adapter = get_adapter(pay.gateway)
	status, paid_amount, raw = adapter.fetch_status(pay)
	frappe.db.set_value("SaaS Payment", pay.name, "response", json.dumps(raw, default=str)[:60000], update_modified=False)
	if status == "Paid":
		if flt(paid_amount) + 0.01 < flt(pay.amount):
			frappe.log_error(title="SaaS payment amount mismatch", message=f"{pay.name}: expected {pay.amount}, got {paid_amount}")
			frappe.db.set_value("SaaS Payment", pay.name, "status", "Failed")
			return "Failed"
		apply_payment(pay.name)
		return "Paid"
	if status == "Failed":
		frappe.db.set_value("SaaS Payment", pay.name, "status", "Failed")
	return status


def apply_payment(payment_name: str):
	"""Idempotently book a successful payment (row-locked)."""
	frappe.db.sql("select name from `tabSaaS Payment` where name=%s for update", payment_name)
	pay = frappe.get_doc("SaaS Payment", payment_name)
	if pay.processed:
		return
	if pay.purpose == "Wallet Top-up":
		wallet.credit(pay.customer, pay.amount, "SaaS Payment", pay.name, _("Wallet top-up"))
	elif pay.invoice:
		mark_paid(pay.invoice, payment=pay.name)
	pay.db_set({"status": "Paid", "processed": 1, "paid_on": now_datetime()})


def pay_from_wallet(invoice: str):
	inv = frappe.get_doc("SaaS Invoice", invoice)
	if inv.status == "Paid":
		return inv
	amount = flt(inv.outstanding_amount or inv.grand_total)
	wallet.debit(inv.customer, amount, "SaaS Invoice", inv.name, _("Payment of {0}").format(inv.name))
	frappe.get_doc(
		{
			"doctype": "SaaS Payment",
			"customer": inv.customer,
			"purpose": "Invoice",
			"invoice": inv.name,
			"amount": amount,
			"method": "Wallet",
			"status": "Paid",
			"processed": 1,
			"paid_on": now_datetime(),
		}
	).insert(ignore_permissions=True)
	mark_paid(inv.name, payment="wallet")
	return frappe.get_doc("SaaS Invoice", inv.name)


def try_auto_pay(inv) -> bool:
	if inv.status == "Paid":
		return True
	if wallet.balance(inv.customer) >= flt(inv.outstanding_amount or inv.grand_total) > 0:
		pay_from_wallet(inv.name)
		return True
	return False


def mark_paid(invoice: str, payment: str | None = None, note: str | None = None):
	frappe.db.sql("select name from `tabSaaS Invoice` where name=%s for update", invoice)
	inv = frappe.get_doc("SaaS Invoice", invoice)
	if inv.status == "Paid":
		return
	inv.db_set({"status": "Paid", "paid_amount": inv.grand_total, "outstanding_amount": 0, "paid_on": now_datetime()})
	if inv.coupon:
		frappe.db.sql("update `tabSaaS Coupon` set redemptions = ifnull(redemptions,0)+1 where name=%s", inv.coupon)
	on_invoice_paid(inv)
	if cint(settings().post_to_erpnext) and flt(inv.grand_total) > 0:
		frappe.enqueue("neotec_saas.saas_hub.billing.erpnext_posting.post_invoice", invoice=inv.name, enqueue_after_commit=True)
	_notify(inv.customer, "Payment received - {0}", "payment_received", {"invoice": inv}, fmt=(inv.name,))


def on_invoice_paid(inv):
	if not inv.subscription:
		return
	sub = frappe.get_doc("SaaS Subscription", inv.subscription)
	if inv.purpose == "Upgrade" and inv.target_plan:
		sub.plan = inv.target_plan
		sub.price = plan_price(sub.plan, sub.billing_cycle)
	elif inv.purpose == "Subscription":
		if inv.target_plan:
			sub.plan = inv.target_plan
		sub.pending_plan = None
		sub.current_period_start = inv.period_start
		sub.current_period_end = inv.period_end
		sub.next_billing_date = add_days(inv.period_end, 1)
		sub.price = plan_price(sub.plan, sub.billing_cycle)
	was_suspended = sub.status == "Suspended"
	sub.status = "Active"
	sub.save(ignore_permissions=True)

	if sub.tenant:
		tenant = frappe.get_doc("SaaS Tenant", sub.tenant)
		if tenant.plan != sub.plan:
			tenant.db_set("plan", sub.plan)
		if tenant.status == "Pending":
			from neotec_saas.saas_hub.provisioning import start as start_provisioning

			start_provisioning(tenant.name)
		elif tenant.status in ("Active", "Suspended"):
			frappe.enqueue(
				"neotec_saas.saas_hub.provisioning.push_plan", tenant=tenant.name, resume=was_suspended or tenant.status == "Suspended", enqueue_after_commit=True
			)


# ------------------------------------------------------------------ plan changes
def change_plan(subscription: str, new_plan: str, cycle: str | None = None) -> dict:
	sub = frappe.get_doc("SaaS Subscription", subscription)
	cycle = cycle or sub.billing_cycle
	old_price = plan_price(sub.plan, sub.billing_cycle)
	new_price = plan_price(new_plan, cycle)
	if sub.status == "Trial":
		sub.plan, sub.billing_cycle, sub.price = new_plan, cycle, new_price
		sub.save(ignore_permissions=True)
		frappe.enqueue("neotec_saas.saas_hub.provisioning.push_plan", tenant=sub.tenant, enqueue_after_commit=True)
		return {"changed": True}
	if new_price >= old_price and cycle == sub.billing_cycle:
		# upgrade now, prorated for the remainder of the period
		start, end = getdate(sub.current_period_start or nowdate()), getdate(sub.current_period_end or nowdate())
		total_days = max((end - start).days + 1, 1)
		left = max((end - getdate(nowdate())).days + 1, 0)
		amount = flt((new_price - old_price) * left / total_days, 2)
		inv = make_invoice(
			sub, purpose="Upgrade", target_plan=new_plan, amount=amount,
			description=_("Upgrade to {0} for remaining {1} days").format(new_plan, left),
		)
		if inv.status != "Paid":
			try_auto_pay(inv)
		return {"invoice": inv.name, "amount": inv.grand_total, "status": frappe.db.get_value("SaaS Invoice", inv.name, "status")}
	# downgrade / cycle change at renewal
	sub.pending_plan = new_plan
	sub.billing_cycle = cycle
	sub.save(ignore_permissions=True)
	return {"scheduled": True, "effective": str(sub.next_billing_date)}


# ------------------------------------------------------------------ scheduler
def run_daily_billing():
	s = settings()
	today = getdate(nowdate())
	grace = cint(s.grace_days or 7)

	# 1. trials ending
	for sub in frappe.get_all("SaaS Subscription", filters={"status": "Trial", "trial_end": ["<", today]}, pluck="name"):
		_safe(_end_trial, sub)
	# 2. renewals
	for sub in frappe.get_all(
		"SaaS Subscription",
		filters={"status": "Active", "auto_renew": 1, "next_billing_date": ["<=", today]},
		pluck="name",
	):
		_safe(_renew, sub)
	# 3. non-renewing subscriptions that reached period end
	for sub in frappe.get_all(
		"SaaS Subscription",
		filters={"status": "Active", "auto_renew": 0, "current_period_end": ["<", today]},
		pluck="name",
	):
		_safe(_expire, sub)
	# 4. overdue + suspension
	for inv in frappe.get_all(
		"SaaS Invoice", filters={"status": ["in", ["Unpaid", "Overdue"]], "due_date": ["<", today]}, fields=["name", "due_date", "subscription", "purpose"]
	):
		frappe.db.set_value("SaaS Invoice", inv.name, "status", "Overdue", update_modified=False)
		if inv.subscription and inv.purpose == "Subscription" and (today - getdate(inv.due_date)).days > grace:
			_safe(_suspend, inv.subscription)
	# 5. trial reminders
	for sub in frappe.get_all(
		"SaaS Subscription", filters={"status": "Trial", "trial_end": add_days(today, 3)}, fields=["name", "customer", "trial_end"]
	):
		_notify(sub.customer, "Your trial ends on {0}", "trial_ending", {"subscription": sub}, fmt=(sub.trial_end,))


def _safe(fn, *args):
	try:
		fn(*args)
		frappe.db.commit()
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title=f"SaaS billing: {fn.__name__} {args}")


def _end_trial(name):
	sub = frappe.get_doc("SaaS Subscription", name)
	if frappe.get_cached_value("SaaS Plan", sub.plan, "is_free"):
		sub.status = "Active"
		sub.current_period_start = nowdate()
		sub.current_period_end = add_years(nowdate(), 100)
		sub.next_billing_date = None
		sub.save(ignore_permissions=True)
		return
	inv = make_invoice(sub, period_start=add_days(sub.trial_end, 1))
	if not try_auto_pay(inv):
		sub.reload()
		sub.status = "Past Due"
		sub.save(ignore_permissions=True)
		_notify(sub.customer, "Invoice {0} is due", "invoice_due", {"invoice": inv}, fmt=(inv.name,))
		frappe.enqueue("neotec_saas.saas_hub.provisioning.push_plan", tenant=sub.tenant, enqueue_after_commit=True)


def _renew(name):
	sub = frappe.get_doc("SaaS Subscription", name)
	inv = make_invoice(sub, period_start=sub.next_billing_date)
	if not try_auto_pay(inv):
		sub.reload()
		sub.status = "Past Due"
		sub.save(ignore_permissions=True)
		_notify(sub.customer, "Invoice {0} is due", "invoice_due", {"invoice": inv}, fmt=(inv.name,))


def _expire(name):
	sub = frappe.get_doc("SaaS Subscription", name)
	sub.status = "Cancelled"
	sub.cancelled_on = nowdate()
	sub.save(ignore_permissions=True)
	if sub.tenant:
		frappe.enqueue("neotec_saas.saas_hub.provisioning.set_tenant_status", tenant=sub.tenant, status="Read Only", enqueue_after_commit=True)


def _suspend(name):
	sub = frappe.get_doc("SaaS Subscription", name)
	if sub.status == "Suspended":
		return
	sub.status = "Suspended"
	sub.save(ignore_permissions=True)
	if sub.tenant:
		frappe.enqueue("neotec_saas.saas_hub.provisioning.set_tenant_status", tenant=sub.tenant, status="Suspended", enqueue_after_commit=True)
		_notify(sub.customer, "Your ERP has been suspended", "suspended", {"subscription": sub})


# ------------------------------------------------------------------ email
def _notify(customer: str, subject: str, template: str, ctx: dict, fmt=()):
	"""Email in the recipient's language (subject translated for them, body RTL/LTR by language)."""
	try:
		c = frappe.get_cached_doc("SaaS Customer", customer)
		s = settings()
		lang = "ar" if c.language == "ar" else "en"
		brand = (s.brand_name_ar if lang == "ar" and s.brand_name_ar else s.brand_name) or "Neotec Cloud"
		ctx = dict(
			ctx, customer=c, language=lang, brand=s.brand_name, brand_ar=s.brand_name_ar,
			account_url=f"{(s.portal_base_url or frappe.utils.get_url()).rstrip('/')}/cloud",
		)
		frappe.sendmail(
			recipients=[c.email],
			subject=f"{brand}: {_(subject, lang=lang).format(*fmt)}",
			template=f"nsaas_{template}",
			args=ctx,
			now=False,
		)
	except Exception:
		frappe.log_error(title=f"SaaS email {template} failed")
