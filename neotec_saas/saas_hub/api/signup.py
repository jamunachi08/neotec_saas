"""Public signup flow: account -> email OTP -> company + plan -> pay or trial -> provision."""

import hashlib
import json
import random
import re

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import add_days, add_to_date, cint, flt, get_datetime, now_datetime, nowdate, validate_email_address

BUSINESS_TYPES = (
	"Retail", "Wholesale & Distribution", "Services", "Manufacturing", "Construction & Contracting",
	"Restaurants & Cafes", "Healthcare", "Education", "Other",
)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _settings():
	return frappe.get_cached_doc("SaaS Settings")


def _require_control_plane():
	s = _settings()
	if s.platform_role != "Control Plane" or not s.allow_signup:
		frappe.throw(_("Signups are closed"), frappe.PermissionError)
	return s


def _otp_hash(req: str, otp: str) -> str:
	return hashlib.sha256(f"{req}:{otp}:{frappe.local.site}".encode()).hexdigest()


@frappe.whitelist(allow_guest=True)
def plans():
	rows = frappe.get_all(
		"SaaS Plan",
		filters={"enabled": 1, "is_public": 1},
		fields=[
			"name", "plan_name", "plan_name_ar", "monthly_price", "yearly_price", "currency", "trial_days", "is_free",
			"highlight", "max_users", "max_companies", "max_storage_mb", "include_zatca", "tenancy_modes",
			"description", "description_ar", "features_en", "features_ar", "hosting_region", "hosting_region_ar",
		],
		order_by="sort_order asc, monthly_price asc",
	)
	from neotec_saas.saas_hub.billing.engine import active_offers, best_offer

	offers = active_offers()
	for p in rows:
		for cycle, price in (("Monthly", p.monthly_price), ("Yearly", p.yearly_price)):
			o, amt = best_offer(p.name, cycle, flt(price), True, offers)
			p[f"offer_{cycle.lower()}"] = (
				{"name": o.name, "discount": amt, "price": flt(price) - amt, "badge_en": o.badge_en, "badge_ar": o.badge_ar} if o else None
			)
	s = _settings()
	from neotec_saas.saas_hub.catalog import public_catalog

	return {
		"catalog": public_catalog(rows),
		"banners": [{"en": o.banner_en, "ar": o.banner_ar or o.banner_en} for o in offers if o.show_banner and (o.banner_en or o.banner_ar)],
		"plans": rows,
		"vat_rate": s.vat_rate,
		"prices_include_vat": s.prices_include_vat,
		"root_domain": s.root_domain,
		"default_tenancy_mode": s.default_tenancy_mode,
	}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=8, seconds=3600)
def start(full_name: str, email: str, password: str, mobile: str | None = None, language: str = "en", ref: str | None = None):
	s = _require_control_plane()
	email = (email or "").strip().lower()
	full_name = (full_name or "").strip()
	if not full_name or not EMAIL_RE.match(email):
		frappe.throw(_("Enter your name and a valid email"))
	validate_email_address(email, throw=True)
	if cint(s.require_mobile) and not (mobile or "").strip():
		frappe.throw(_("Mobile number is required"))
	if len(password or "") < 8:
		frappe.throw(_("Password must be at least 8 characters"))

	existing = frappe.db.get_value("User", email, ["name", "enabled"], as_dict=True)
	if existing and (existing.enabled or not frappe.db.exists("SaaS Signup Request", {"email": email, "verified": 0})):
		# enabled account, or a disabled user that never came through signup (e.g. ex-staff)
		frappe.throw(_("This email is already registered. Please log in."), title=_("Account exists"))

	if existing:
		user = frappe.get_doc("User", email)
	else:
		first, _sp, last = full_name.partition(" ")
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": first,
				"last_name": last,
				"mobile_no": mobile,
				"enabled": 0,
				"user_type": "Website User",
				"send_welcome_email": 0,
				"language": "ar" if language == "ar" else "en",
			}
		)
		user.flags.ignore_permissions = True
		user.flags.no_welcome_mail = True
		user.insert(ignore_permissions=True)
	user.add_roles("SaaS Customer")
	# the password is applied only when THIS request's code is verified, so someone who
	# merely knows a pending email cannot set the password the real owner will end up with
	from frappe.utils.password import encrypt

	otp = f"{random.SystemRandom().randint(0, 999999):06d}"
	req = frappe.get_doc(
		{
			"doctype": "SaaS Signup Request",
			"email": email,
			"full_name": full_name,
			"mobile": mobile,
			"language": language,
			"user": email,
			"expires_on": add_to_date(now_datetime(), minutes=cint(s.otp_expiry_minutes or 10)),
			"ip_address": frappe.local.request_ip,
			"referral_code": (ref or "").strip().upper()[:12] or None,
		}
	).insert(ignore_permissions=True)
	req.db_set({"otp_hash": _otp_hash(req.name, otp), "password_enc": encrypt(password)})
	_send_otp(email, full_name, otp, language)
	return {"request": req.name}


def _send_otp(email, name, otp, language):
	from neotec_saas.saas_hub.billing.engine import brand_color

	s = _settings()
	frappe.sendmail(
		recipients=[email],
		subject=(f"رمز التحقق {otp} - {s.brand_name_ar or s.brand_name}" if language == "ar" else f"{otp} is your {s.brand_name} verification code"),
		template="nsaas_otp",
		args={"otp": otp, "name": name, "brand": s.brand_name, "brand_ar": s.brand_name_ar, "minutes": s.otp_expiry_minutes or 10, "language": language,
			"brand_color": brand_color()},
		now=True,
	)


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=10, seconds=900)
def resend(request: str):
	s = _require_control_plane()
	req = frappe.get_doc("SaaS Signup Request", request)
	if req.verified:
		return {"verified": True}
	otp = f"{random.SystemRandom().randint(0, 999999):06d}"
	req.db_set({"otp_hash": _otp_hash(req.name, otp), "attempts": 0, "expires_on": add_to_date(now_datetime(), minutes=cint(s.otp_expiry_minutes or 10))})
	_send_otp(req.email, req.full_name, otp, req.language)
	return {"sent": True}


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=20, seconds=900)
def verify(request: str, otp: str):
	_require_control_plane()
	req = frappe.get_doc("SaaS Signup Request", request)
	if req.verified:
		frappe.throw(_("Already verified. Please log in."))
	if cint(req.attempts) >= 5:
		frappe.throw(_("Too many attempts. Request a new code."))
	if get_datetime(req.expires_on) < now_datetime():
		frappe.throw(_("Code expired. Request a new code."))
	if _otp_hash(req.name, (otp or "").strip()) != req.otp_hash:
		req.db_set("attempts", cint(req.attempts) + 1)
		frappe.db.commit()
		frappe.throw(_("Incorrect code"))

	from frappe.utils.password import decrypt, update_password

	if req.password_enc:
		update_password(req.user, decrypt(req.password_enc))
	req.db_set({"verified": 1, "otp_hash": None, "password_enc": None})
	frappe.db.set_value("User", req.user, "enabled", 1)
	cust = frappe.db.get_value("SaaS Customer", {"email": req.email}, "name")
	if not cust:
		cust = frappe.get_doc(
			{
				"doctype": "SaaS Customer",
				"full_name": req.full_name,
				"email": req.email,
				"mobile": req.mobile,
				"user": req.user,
				"language": "ar" if req.language == "ar" else "en",
				"referred_by": _referrer(req.referral_code, req.email),
			}
		).insert(ignore_permissions=True).name
	frappe.db.commit()
	frappe.local.login_manager.login_as(req.user)
	return {"customer": cust}


def _referrer(code, email):
	if not code or not cint(_settings().referral_enabled):
		return None
	ref = frappe.db.get_value("SaaS Customer", {"referral_code": code}, ["name", "email"], as_dict=True)
	if not ref or ref.email == email:
		return None
	return ref.name


@frappe.whitelist(allow_guest=True)
@rate_limit(limit=60, seconds=600)
def check_subdomain(subdomain: str):
	from neotec_saas.saas_hub.doctype.saas_tenant.saas_tenant import validate_subdomain

	try:
		sub = validate_subdomain(subdomain)
	except frappe.ValidationError as exc:
		frappe.clear_messages()
		return {"available": False, "reason": str(exc)}
	taken = frappe.db.exists("SaaS Tenant", {"subdomain": sub})
	return {"available": not taken, "subdomain": sub, "reason": _("Already taken") if taken else None}


def current_customer(throw=True):
	if frappe.session.user == "Guest":
		if throw:
			frappe.throw(_("Please log in"), frappe.AuthenticationError)
		return None
	name = frappe.db.get_value("SaaS Customer", {"user": frappe.session.user}, "name") or frappe.db.get_value(
		"SaaS Customer", {"email": frappe.session.user}, "name"
	)
	if not name and throw:
		frappe.throw(_("No customer account for this login"), frappe.PermissionError)
	return frappe.get_doc("SaaS Customer", name) if name else None


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=10, seconds=3600)
def create_company(
	company_name: str,
	subdomain: str,
	plan: str,
	billing_cycle: str = "Monthly",
	tenancy_mode: str | None = None,
	vat_number: str | None = None,
	cr_number: str | None = None,
	city: str | None = None,
	coupon: str | None = None,
	company_name_ar: str | None = None,
	business_type: str | None = None,
	business_description: str | None = None,
	modules: str | list | None = None,
	extra_users: int = 0,
):
	s = _require_control_plane()
	cust = current_customer()
	if cust.status == "Blocked":
		frappe.throw(_("Account blocked. Contact support."))
	p = frappe.get_doc("SaaS Plan", plan)
	if not (p.enabled and p.is_public):
		frappe.throw(_("Plan not available"))
	billing_cycle = "Yearly" if billing_cycle == "Yearly" else "Monthly"
	company_name = (company_name or "").strip()
	if len(company_name) < 2:
		frappe.throw(_("Enter your company name"))
	if vat_number:
		from neotec_saas.saas_fatoora.utils import is_valid_vat

		vat_number = vat_number.strip()
		if not is_valid_vat(vat_number):
			frappe.throw(_("VAT number must be 15 digits, starting and ending with 3"))

	modes = {"Both": ("Dedicated Database", "Shared Database")}.get(p.tenancy_modes, (p.tenancy_modes,))
	mode = tenancy_mode if tenancy_mode in modes else (s.default_tenancy_mode if s.default_tenancy_mode in modes else modes[0])

	open_tenants = frappe.db.count("SaaS Tenant", {"customer": cust.name, "status": ["in", ["Pending", "Provisioning"]]})
	if open_tenants >= 2:
		frappe.throw(_("You already have companies being set up. Please wait for them to finish."))

	from neotec_saas.saas_hub import catalog as cat_mod

	selection = []
	if cat_mod.uses_catalog():
		chosen = json.loads(modules) if isinstance(modules, str) and modules.strip().startswith("[") else (modules or [])
		if isinstance(chosen, str):
			chosen = [x for x in chosen.split(",") if x]
		info = cat_mod.plan_info(p)
		if not chosen:  # nothing sent (older page): the plan's included modules
			chosen = sorted(info["included"])
		selection = cat_mod.select_modules(chosen, cat_mod.catalog(), info)
		extra_users = max(cint(extra_users), 0)
		if info["max_extra_users"] and extra_users > info["max_extra_users"]:
			frappe.throw(_("This plan allows up to {0} extra users").format(info["max_extra_users"]))
		if p.is_free and (extra_users or any(x["source"] == "Add-on" for x in selection)):
			frappe.throw(_("Extra users and add-on modules need a paid plan"))
	else:
		extra_users = 0

	coupon = (coupon or "").strip().upper() or None
	if coupon and not frappe.db.exists("SaaS Coupon", {"name": coupon, "enabled": 1}):
		frappe.throw(_("Invalid coupon code"))

	tenant = frappe.get_doc(
		{
			"doctype": "SaaS Tenant",
			"customer": cust.name,
			"company_name": company_name,
			"company_name_ar": (company_name_ar or "").strip() or None,
			"business_type": business_type if business_type in BUSINESS_TYPES else None,
			"business_description": (business_description or "").strip()[:1000] or None,
			"subdomain": subdomain,
			"plan": p.name,
			"tenancy_mode": mode,
			"admin_email": cust.email,
			"admin_full_name": cust.full_name,
			"language": cust.language or "en",
			"vat_number": vat_number,
			"cr_number": cr_number,
			"city": city or "Riyadh",
			"status": "Pending",
		}
	)
	if frappe.db.exists("SaaS Tenant", {"subdomain": tenant.subdomain}):
		frappe.throw(_("Subdomain already taken"))
	tenant.insert(ignore_permissions=True)

	trial_days = cint(p.trial_days if p.trial_days is not None else s.default_trial_days)
	first_company = not frappe.db.exists("SaaS Subscription", {"customer": cust.name})
	bonus_note = []
	if not p.is_free and first_company:
		from neotec_saas.saas_hub.billing.engine import extra_trial_days

		days, offer = extra_trial_days(p.name)
		if days:
			trial_days += days
			bonus_note.append(offer.offer_name)
			frappe.db.sql("update `tabSaaS Offer` set redemptions = ifnull(redemptions,0)+1 where name=%s", offer.name)
		if cust.referred_by and cint(s.referral_enabled) and cint(s.referral_bonus_days):
			trial_days += cint(s.referral_bonus_days)
			bonus_note.append("referral")
	is_trial = not p.is_free and trial_days > 0
	sub = frappe.get_doc(
		{
			"doctype": "SaaS Subscription",
			"customer": cust.name,
			"tenant": tenant.name,
			"plan": p.name,
			"billing_cycle": billing_cycle,
			"coupon": coupon,
			"status": "Trial" if is_trial else ("Active" if p.is_free else "Past Due"),
			"trial_end": add_days(nowdate(), trial_days) if is_trial else None,
			"current_period_start": nowdate() if (is_trial or p.is_free) else None,
			"current_period_end": add_days(nowdate(), trial_days) if is_trial else None,
			"next_billing_date": add_days(nowdate(), trial_days + 1) if is_trial else None,
			"extra_users": extra_users,
		}
	)
	cat_mod.set_modules(sub, selection)
	sub.flags.nsaas_no_push = True
	sub.insert(ignore_permissions=True)
	tenant.db_set("subscription", sub.name)

	if cust.company_name != company_name or (vat_number and not cust.vat_number):
		cust.db_set({"company_name": cust.company_name or company_name, "vat_number": cust.vat_number or vat_number, "cr_number": cust.cr_number or cr_number})

	from neotec_saas.saas_hub.billing.engine import make_invoice, try_auto_pay
	from neotec_saas.saas_hub.provisioning import start as start_provisioning

	if is_trial or p.is_free:
		start_provisioning(tenant.name)
		return {"tenant": tenant.name, "needs_payment": False, "trial_days": trial_days if is_trial else 0}

	inv = make_invoice(sub, period_start=nowdate())
	if try_auto_pay(inv):
		return {"tenant": tenant.name, "needs_payment": False}
	return {"tenant": tenant.name, "needs_payment": True, "invoice": inv.name, "amount": inv.grand_total}
