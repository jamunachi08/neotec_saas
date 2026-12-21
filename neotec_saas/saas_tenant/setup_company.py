"""Company bootstrap on a tenant (dedicated) or pool (shared) site with KSA defaults."""

import json

import frappe
from frappe.utils import cint, getdate, nowdate


def _state(tid, status, message=None, error=None):
	from .api import set_job_state

	set_job_state(tid, status, message, error)


# ------------------------------------------------------------------ dedicated
def run_bootstrap(payload: dict | str):
	if isinstance(payload, str):
		payload = json.loads(payload)
	tid = payload.get("tenant_id")
	frappe.flags.nsaas_system = True
	try:
		_state(tid, "running", "Completing setup wizard")
		company = _complete_setup_wizard(payload)
		_state(tid, "running", "Creating administrator")
		_ensure_admin(payload, company, roles=["System Manager", "Accounts Manager", "Sales Manager", "Purchase Manager", "Stock Manager", "Fatoora Manager", "Tenant Admin"])
		_state(tid, "running", "Applying Saudi VAT and ZATCA defaults")
		ksa_defaults(company, payload)
		if payload.get("plan"):
			from .api import apply_plan_local

			apply_plan_local(payload["plan"])
		frappe.db.commit()
		_ai_seed(tid, payload)
		_state(tid, "done", "Ready")
	except Exception as exc:
		frappe.db.rollback()
		frappe.log_error(title=f"Tenant bootstrap failed {tid}")
		_state(tid, "failed", error=str(exc)[:1500])
		raise


def _ai_seed(tid, payload, shared=False):
	"""Optional AI starter data from the signup description; never fails the setup."""
	if not payload.get("business_description"):
		return
	try:
		_state(tid, "running", "Preparing starter items with Neotec AI")
		from neotec_saas.saas_ai.onboarding import seed

		frappe.flags.nsaas_system = True
		seed(payload, tenant_id=tid if shared else None)
		frappe.db.commit()
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title=f"AI onboarding skipped for {tid}")


def _lang_name(code):
	return frappe.db.get_value("Language", code, "language_name") or ("العربية" if code == "ar" else "English")


def _complete_setup_wizard(p) -> str:
	if cint(frappe.db.get_single_value("System Settings", "setup_complete")):
		if not frappe.db.exists("Company", p["company_name"]):
			return _create_company(p)
		return p["company_name"]
	year = getdate(nowdate()).year
	args = {
		"language": _lang_name(p.get("language") or "en"),
		"country": "Saudi Arabia",
		"timezone": "Asia/Riyadh",
		"currency": "SAR",
		"full_name": p.get("admin_full_name") or "Administrator",
		"email": p.get("admin_email"),
		"password": frappe.generate_hash(length=24),
		"company_name": p["company_name"],
		"company_abbr": p.get("company_abbr") or "CO",
		"chart_of_accounts": "Standard",
		"fy_start_date": f"{year}-01-01",
		"fy_end_date": f"{year}-12-31",
		"setup_demo": 0,
		"company_tagline": "",
		"bank_account": "",
	}
	from frappe.desk.page.setup_wizard.setup_wizard import setup_complete

	frappe.flags.in_setup_wizard = True
	try:
		result = setup_complete(args)
	finally:
		frappe.flags.in_setup_wizard = False
	if isinstance(result, dict) and result.get("status") == "registered":
		pass
	frappe.db.commit()
	if not frappe.db.exists("Company", p["company_name"]):
		# some versions run stages in the background; fall back to a direct create
		return _create_company(p)
	return p["company_name"]


def _create_company(p) -> str:
	abbr = p.get("company_abbr") or "CO"
	base_abbr, i = abbr, 1
	while frappe.db.exists("Company", {"abbr": abbr}):
		i += 1
		abbr = f"{base_abbr}{i}"
	c = frappe.get_doc(
		{
			"doctype": "Company",
			"company_name": p["company_name"],
			"abbr": abbr,
			"country": "Saudi Arabia",
			"default_currency": "SAR",
			"chart_of_accounts": "Standard",
			"create_chart_of_accounts_based_on": "Standard Template",
			"tax_id": p.get("vat_number"),
		}
	)
	c.insert(ignore_permissions=True)
	_ensure_fiscal_year(c.name)
	return c.name


def _ensure_fiscal_year(company):
	year = getdate(nowdate()).year
	name = str(year)
	if frappe.db.exists("Fiscal Year", name):
		fy = frappe.get_doc("Fiscal Year", name)
		if fy.get("companies") and not any(r.company == company for r in fy.companies):
			fy.append("companies", {"company": company})
			fy.save(ignore_permissions=True)
		return
	frappe.get_doc(
		{"doctype": "Fiscal Year", "year": name, "year_start_date": f"{year}-01-01", "year_end_date": f"{year}-12-31"}
	).insert(ignore_permissions=True)


def _ensure_admin(p, company, roles, tenant_id=None):
	email = (p.get("admin_email") or "").lower()
	if not email:
		return None
	if not frappe.db.exists("User", email):
		first, _sp, last = (p.get("admin_full_name") or email).partition(" ")
		u = frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": first, "last_name": last, "send_welcome_email": 0,
			 "language": "ar" if p.get("language") == "ar" else "en"}
		)
		if tenant_id and frappe.db.has_column("User", "nsaas_tenant"):
			u.nsaas_tenant = tenant_id
		u.flags.ignore_permissions = True
		u.insert(ignore_permissions=True)
	u = frappe.get_doc("User", email)
	if tenant_id and frappe.db.has_column("User", "nsaas_tenant") and u.get("nsaas_tenant") != tenant_id:
		u.db_set("nsaas_tenant", tenant_id)
	u.add_roles(*[r for r in roles if frappe.db.exists("Role", r)])
	frappe.defaults.set_user_default("company", company, email)
	return email


# ------------------------------------------------------------------ shared pool
def run_shared(payload: dict | str):
	if isinstance(payload, str):
		payload = json.loads(payload)
	tid = payload.get("tenant_id")
	frappe.flags.nsaas_system = True
	try:
		_state(tid, "running", "Creating company")
		email = (payload.get("admin_email") or "").lower()
		owner = frappe.db.get_value("User", email, "nsaas_tenant") if frappe.db.exists("User", email) else None
		if frappe.db.exists("User", email) and owner != tid:
			# the email is platform staff or belongs to another tenant in this pool: never move it
			raise Exception(
				f"{email} already has an account on this shared pool. Use a dedicated plan or another pool for this company."
			)

		existing_tc = frappe.db.get_value("SaaS Tenant Company", tid, "company")
		if existing_tc:
			company = existing_tc  # retry of the same tenant
		else:
			# never reuse a company that already exists in the pool (it may be the operator's own
			# or another tenant's): give the new tenant its own uniquely named company
			name = payload["company_name"]
			if frappe.db.exists("Company", name):
				name = f"{name} ({tid})"
			if frappe.db.exists("Company", name):
				raise Exception(f"Company {name} already exists in this pool")
			company = _create_company(dict(payload, company_name=name))

		if not frappe.db.exists("SaaS Tenant Company", tid):
			frappe.get_doc(
				{"doctype": "SaaS Tenant Company", "tenant_id": tid, "company": company, "status": "Trial"}
			).insert(ignore_permissions=True)

		_state(tid, "running", "Creating administrator")
		roles = [r.strip() for r in (frappe.get_cached_doc("SaaS Settings").shared_tenant_roles or "").split(",") if r.strip()]
		roles = [r for r in roles if r not in ("System Manager", "Administrator")]
		email = _ensure_admin(payload, company, roles, tenant_id=tid)
		if email:
			restrict_user_to_company(email, company)
			frappe.db.set_value("SaaS Tenant Company", tid, "admin_user", email)
		from .isolation import clear_user_cache

		clear_user_cache(email)

		_state(tid, "running", "Applying Saudi VAT and ZATCA defaults")
		ksa_defaults(company, payload)
		if payload.get("plan"):
			from .api import apply_plan_local

			apply_plan_local(payload["plan"])
		frappe.db.commit()
		_ai_seed(tid, payload, shared=True)
		_state(tid, "done", "Ready")
	except Exception as exc:
		frappe.db.rollback()
		frappe.log_error(title=f"Shared tenant setup failed {tid}")
		_state(tid, "failed", error=str(exc)[:1500])
		raise


def restrict_user_to_company(user, company):
	if not frappe.db.exists("User Permission", {"user": user, "allow": "Company", "for_value": company}):
		frappe.get_doc(
			{"doctype": "User Permission", "user": user, "allow": "Company", "for_value": company, "apply_to_all_doctypes": 1, "is_default": 1}
		).insert(ignore_permissions=True)


# ------------------------------------------------------------------ KSA defaults
DOMAIN_MAP = {"Retail": "Retail", "Wholesale & Distribution": "Distribution", "Services": "Services", "Manufacturing": "Manufacturing", "Restaurants & Cafes": "Retail"}


def ksa_defaults(company: str, p: dict):
	c = frappe.get_doc("Company", company)
	if p.get("vat_number") and not c.tax_id:
		c.db_set("tax_id", p["vat_number"])
	extra = {}
	if p.get("company_name_ar") and c.meta.has_field("company_name_ar"):
		extra["company_name_ar"] = p["company_name_ar"]
	if p.get("cr_number") and c.meta.has_field("cr_number"):
		extra["cr_number"] = p["cr_number"]
	if p.get("business_type") and c.meta.has_field("nsaas_business_type"):
		extra["nsaas_business_type"] = p["business_type"]
		domain = DOMAIN_MAP.get(p["business_type"])
		if domain and c.meta.has_field("domain") and frappe.db.exists("Domain", domain):
			extra["domain"] = domain
	if extra:
		c.db_set(extra)
	try:
		from neotec_saas.saas_fatoora.uom import ensure_saudi_uoms

		ensure_saudi_uoms()
	except Exception:
		frappe.log_error(title="Saudi UOM seeding failed")
	tax_account = _vat_account(c)
	if tax_account:
		_tax_template("Sales Taxes and Charges Template", c, tax_account, default=True)
		_tax_template("Purchase Taxes and Charges Template", c, tax_account, default=True)
	_fatoora_device(c, p)


def _vat_account(c):
	name = frappe.db.get_value("Account", {"company": c.name, "account_name": "VAT 15%"}, "name")
	if name:
		return name
	parent = frappe.db.get_value("Account", {"company": c.name, "account_name": "Duties and Taxes", "is_group": 1}, "name")
	if not parent:
		parent = frappe.db.get_value("Account", {"company": c.name, "root_type": "Liability", "is_group": 1}, "name", order_by="lft desc")
	if not parent:
		return None
	acc = frappe.get_doc(
		{"doctype": "Account", "account_name": "VAT 15%", "parent_account": parent, "company": c.name,
		 "account_type": "Tax", "tax_rate": 15, "is_group": 0}
	).insert(ignore_permissions=True)
	return acc.name


def _tax_template(doctype, c, account, default=False):
	title = "KSA VAT 15%"
	if frappe.db.exists(doctype, {"title": title, "company": c.name}):
		return
	t = frappe.get_doc(
		{
			"doctype": doctype,
			"title": title,
			"company": c.name,
			"is_default": 1 if default else 0,
			"taxes": [
				{"charge_type": "On Net Total", "account_head": account, "rate": 15, "description": "VAT 15% / ضريبة القيمة المضافة",
				 **({"category": "Total", "add_deduct_tax": "Add"} if doctype.startswith("Purchase") else {})}
			],
		}
	)
	t.insert(ignore_permissions=True)


def _fatoora_device(c, p):
	if frappe.db.exists("Fatoora Device", {"company": c.name}):
		return
	from neotec_saas.saas_fatoora.utils import is_valid_vat

	vat = p.get("vat_number") or c.tax_id
	if not is_valid_vat(vat or ""):
		return  # customer will add VAT later from the ZATCA screen
	d = frappe.get_doc(
		{
			"doctype": "Fatoora Device",
			"device_name": f"{c.name} - Main",
			"company": c.name,
			"is_default": 1,
			"environment": "Simulation",
			"seller_name": c.company_name,
			"seller_name_ar": p.get("company_name_ar"),
			"vat_number": vat,
			"crn": p.get("cr_number") or "0000000000",
			"crn_scheme": "CRN",
			"street": "-",
			"building_no": "0000",
			"additional_no": "0000",
			"district": "-",
			"city": p.get("city") or "Riyadh",
			"postal_code": "00000",
		}
	)
	d.flags.ignore_mandatory = True
	try:
		d.insert(ignore_permissions=True)
	except frappe.ValidationError:
		frappe.log_error(title="Fatoora Device placeholder not created")  # customer adds it from Fatoora Device
