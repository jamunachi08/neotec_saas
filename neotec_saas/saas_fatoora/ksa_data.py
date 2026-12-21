"""ZATCA data rules shared by invoices, addresses, devices and self-billing.

Pure checks (offline-tested) plus the Address hook. Neotec Fatoora reads only its own fields and
standard ERPNext fields; fields added by other e-invoicing apps are never used.
"""

import frappe
from frappe import _

# Text that ERPNext or users put in by default and that is not a reason
PLACEHOLDER_REASONS = {"", "no remarks", "no remark", "remarks", "none", "nil", "na", "n/a", "-", ".", "..", "x", "test", "return",
	"credit note", "debit note", "credit", "debit", "adjustment", "cn", "dn"}
MIN_REASON = 5


def reason_error(text) -> str | None:
	"""Why a credit/debit note reason (KSA-10) is not acceptable, or None (pure)."""
	t = " ".join((text or "").split())
	if t.lower().strip(" .") in PLACEHOLDER_REASONS:
		return _("Enter the real reason for this credit or debit note, for example 'Goods returned damaged' or 'Price corrected'. ZATCA requires it.")
	if len(t) < MIN_REASON:
		return _("The credit or debit note reason is too short. Describe why the original invoice changed.")
	return None


_TO_ASCII = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def normalize_number(value) -> str:
	"""Arabic-Indic digits to 0-9 and spaces removed, so '١٢ ٣٤' is stored as '1234' (pure)."""
	return "".join(str(value or "").translate(_TO_ASCII).split())


def digits(value, n) -> bool:
	"""Exactly n characters, every one 0-9: no more, no fewer, no other characters (pure)."""
	v = str(value or "")
	return len(v) == n and all(c in "0123456789" for c in v)


def vat_error(vat) -> str | None:
	v = str(vat or "")
	if digits(v, 15) and v[0] == "3" and v[-1] == "3":
		return None
	return _("VAT number must be exactly 15 digits (0-9), starting and ending with 3. It has {0} characters.").format(len(v))


def party_id_error(scheme, value) -> str | None:
	from .zatca.rules import party_id_problem

	p = party_id_problem(scheme or "", str(value or ""))
	return _("ID ({0}): {1}").format(scheme or "OTH", _(p)) if p else None


def address_errors(a: dict) -> list:
	"""Missing or invalid parts of a Saudi national address (pure). Keys: street, building_no,
	additional_no, district, city, postal_code."""
	out = []
	if not (a.get("street") or "").strip():
		out.append(_("street (Address Line 1)"))
	if not digits(a.get("building_no"), 4):
		out.append(_("building number (4 digits)"))
	if not digits(a.get("additional_no"), 4):
		out.append(_("additional number (4 digits)"))
	if not (a.get("district") or "").strip():
		out.append(_("district"))
	if not (a.get("city") or "").strip():
		out.append(_("city"))
	if not digits(a.get("postal_code"), 5):
		out.append(_("postal code (5 digits)"))
	return out


def from_address_doc(a) -> dict:
	return {"street": a.get("address_line1"), "building_no": a.get("fatoora_building_no"), "additional_no": a.get("fatoora_additional_no"),
		"district": a.get("fatoora_district"), "city": a.get("city"), "postal_code": a.get("pincode")}


def is_saudi(country) -> bool:
	return (country or "").strip().lower() in ("saudi arabia", "sa", "ksa", "المملكة العربية السعودية", "السعودية")


def validate_address(doc, method=None):
	"""Every Saudi address must be a complete national address, so any invoice can use it."""
	if not is_saudi(doc.get("country")) or doc.get("disabled"):
		return
	for f in ("fatoora_building_no", "fatoora_additional_no", "pincode"):
		if doc.get(f):
			doc.set(f, normalize_number(doc.get(f)))
	missing = address_errors(from_address_doc(doc))
	if missing:
		frappe.throw(_("A Saudi address needs the national address for ZATCA: {0}.").format(", ".join(missing)), title=_("ZATCA - address incomplete"))


VAT_BUSINESS, NON_VAT_BUSINESS, INDIVIDUAL, FOREIGN = "VAT Registered Business", "Business Not VAT Registered", "Individual", "Foreign Customer"


def infer_buyer_type(customer_type, tax_id, foreign: bool) -> str:
	"""ZATCA customer type when nobody chose one (an import, the till, a converted lead) (pure)."""
	if foreign:
		return FOREIGN
	if (customer_type or "") == "Company":
		return VAT_BUSINESS if (tax_id or "").strip() else NON_VAT_BUSINESS
	return INDIVIDUAL


def customer_errors(buyer_type, tax_id, id_scheme, id_number) -> list:
	"""What a customer of this ZATCA type still needs (pure)."""
	out = []
	tax_id, id_number = (tax_id or "").strip(), (id_number or "").strip()
	if buyer_type == VAT_BUSINESS:
		if not tax_id:
			out.append(_("Tax ID (VAT number) is required for a VAT registered business"))
		elif vat_error(tax_id):
			out.append(vat_error(tax_id))
	elif buyer_type == NON_VAT_BUSINESS:
		if not id_number:
			out.append(_("ZATCA Buyer ID Number is required for a business that is not VAT registered (usually its CR, 10 digits)"))
		if tax_id and vat_error(tax_id):
			out.append(vat_error(tax_id))
	elif buyer_type == FOREIGN:
		if not tax_id and not id_number:
			out.append(_("A foreign customer needs its tax number in Tax ID, or an ID in ZATCA Buyer ID Number"))
	elif tax_id and vat_error(tax_id):  # individual with a VAT number given
		out.append(vat_error(tax_id))
	if id_number:
		err = party_id_error(id_scheme or "OTH", id_number)
		if err:
			out.append(err)
	return out


def validate_customer(doc, method=None):
	"""Customer: the ZATCA customer type decides which IDs are required, each in its exact format."""
	if doc.get("tax_id"):
		v = str(doc.tax_id).strip()
		doc.tax_id = normalize_number(v) if any(c.isdigit() for c in v) and not any(c.isalpha() for c in v) else v
	if doc.get("fatoora_id_number"):
		doc.fatoora_id_number = normalize_number(doc.fatoora_id_number)
	if not doc.get("fatoora_buyer_type"):
		doc.fatoora_buyer_type = infer_buyer_type(doc.get("customer_type"), doc.get("tax_id"), _foreign_customer(doc))
	if doc.fatoora_buyer_type in (VAT_BUSINESS, NON_VAT_BUSINESS) and doc.get("fatoora_id_number") and not doc.get("fatoora_id_scheme"):
		doc.fatoora_id_scheme = "CRN"
	missing = customer_errors(doc.fatoora_buyer_type, doc.get("tax_id"), doc.get("fatoora_id_scheme"), doc.get("fatoora_id_number"))
	if missing:
		frappe.throw("<br>".join(missing), title=_("ZATCA - customer {0}").format(_(doc.fatoora_buyer_type)))


def _foreign_customer(doc) -> bool:
	addr = doc.get("customer_primary_address")
	return bool(addr) and not is_saudi(frappe.db.get_value("Address", addr, "country"))


def validate_supplier(doc, method=None):
	"""Supplier: CR exactly 10 digits; VAT exact when the supplier is self-billed."""
	if doc.get("fatoora_crn"):
		doc.fatoora_crn = normalize_number(doc.fatoora_crn)
		err = party_id_error("CRN", doc.fatoora_crn)
		if err:
			frappe.throw(err, title=_("ZATCA - supplier CR"))
	saudi = is_saudi(doc.get("country"))
	if doc.get("tax_id") and saudi:
		doc.tax_id = normalize_number(doc.tax_id)
	if doc.get("fatoora_self_billing") or (doc.get("tax_id") and saudi):
		doc.tax_id = normalize_number(doc.get("tax_id"))
		err = vat_error(doc.tax_id)
		if err:
			frappe.throw(err, title=_("ZATCA - supplier VAT number"))
	if doc.get("fatoora_self_billing") and not doc.get("fatoora_crn"):
		frappe.throw(_("A self-billing supplier needs its commercial registration (10 digits): ZATCA requires the seller's ID."), title=_("ZATCA - supplier CR"))
