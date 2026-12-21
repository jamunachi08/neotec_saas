"""Map an ERPNext Sales Invoice / POS Invoice to the neutral dict used by zatca.ubl."""

import json
import uuid as uuidlib

import frappe
from frappe import _
from frappe.utils import cint, flt, get_time, getdate

from .uom import unit_code
from .zatca.constants import CHARGE_REASONS, DISCOUNT_REASONS, PAYMENT_MEANS, VATEX


def seller_from_device(device) -> dict:
	return {
		"name": device.get("seller_name_ar") or device.seller_name,
		"vat": device.vat_number,
		"crn": device.crn,
		"crn_scheme": device.crn_scheme or "CRN",
		"street": device.street,
		"building_no": device.building_no,
		"additional_no": device.additional_no,
		"district": device.district,
		"city": device.city,
		"postal_code": device.postal_code,
		"country": "SA",
	}


def _country_code(country: str) -> str:
	if not country:
		return "SA"
	code = frappe.db.get_value("Country", country, "code")
	return (code or "sa").upper()


def buyer_from_invoice(doc, prefer_arabic=True) -> dict:
	cust = frappe.get_cached_doc("Customer", doc.customer) if doc.get("customer") else None
	buyer = {"name": doc.get("customer_name") or (cust and cust.customer_name)}
	if prefer_arabic and cust and cust.get("fatoora_customer_name_ar"):
		buyer["name"] = cust.fatoora_customer_name_ar
	if cust:
		buyer["vat"] = (doc.get("tax_id") or cust.get("tax_id") or "").strip()
		if cust.get("fatoora_id_number"):
			buyer["id"] = cust.fatoora_id_number
			buyer["id_scheme"] = cust.get("fatoora_id_scheme") or "OTH"
	addr_name = doc.get("customer_address") or (cust and cust.get("customer_primary_address"))
	if addr_name:
		a = frappe.get_cached_doc("Address", addr_name)
		buyer.update(
			street=a.address_line1,
			additional_street=a.address_line2,
			building_no=a.get("fatoora_building_no"),
			additional_no=a.get("fatoora_additional_no"),
			district=a.get("fatoora_district"),
			city=a.city,
			postal_code=a.pincode,
			region=a.state,
			country=_country_code(a.country),
		)
	return buyer


def detect_kind(doc, device) -> str:
	override = (doc.get("fatoora_invoice_type") or "Auto").lower()
	if override in ("standard", "simplified"):
		return override
	if device.invoice_types == "1000":
		return "standard"
	if device.invoice_types == "0100":
		return "simplified"
	cust = frappe.get_cached_doc("Customer", doc.customer) if doc.get("customer") else None
	vat = (doc.get("tax_id") or (cust and cust.get("tax_id")) or "").strip()
	btype = cust and cust.get("fatoora_buyer_type")
	if btype:  # chosen on the customer: businesses (VAT or not) and foreign customers get tax invoices
		return "simplified" if btype == "Individual" else "standard"
	if device.b2b_rule == "Customer Type is Company":
		return "standard" if (cust and cust.customer_type == "Company" and vat) else "simplified"
	return "standard" if vat else "simplified"


def _rates(doc):
	"""VAT rate per tax account; only accounts listed as VAT in Fatoora Settings (all when none listed)."""
	from .tax_setup import vat_base_rates

	return vat_base_rates(doc)


def _payment_means(doc) -> str:
	if doc.get("fatoora_payment_means"):
		return PAYMENT_MEANS.get(doc.fatoora_payment_means, "10")
	if doc.get("is_pos") or doc.doctype == "POS Invoice":
		types = set()
		for p in doc.get("payments") or []:
			if flt(p.amount):
				types.add(frappe.get_cached_value("Mode of Payment", p.mode_of_payment, "type"))
		if types == {"Bank"}:
			return "48"
		return "10"
	return "30"


def _settings():
	from .monitor import settings

	return settings()


def _line_pct(it, base_rates) -> float:
	rates = dict(base_rates)
	if it.get("item_tax_rate"):
		try:
			for acc, r in json.loads(it.item_tax_rate).items():
				if acc in rates:
					rates[acc] = flt(r)
		except ValueError:
			pass
	return flt(sum(rates.values()), 2)


def _vat_inclusive(doc) -> bool:
	from .tax_setup import vat_accounts

	accs = vat_accounts(doc.company)
	return any(cint(t.get("included_in_print_rate")) for t in doc.get("taxes") or [] if not accs or t.account_head in accs)


def flags_for(doc) -> dict:
	return {k: cint(doc.get(f"fatoora_{k}")) for k in ("third_party", "nominal", "export", "summary")}


def subtype_for(doc) -> str:
	if doc.get("is_return"):
		return "credit"
	if doc.get("is_debit_note"):
		return "debit"
	return "prepayment" if cint(doc.get("fatoora_is_prepayment")) else "invoice"


def billing_references(doc) -> list:
	refs = [doc.return_against] if doc.get("return_against") else []
	for r in doc.get("fatoora_billing_references") or []:
		ref = r.get("reference_invoice") or (r.get("legacy_invoice_no") or "").strip()
		if ref and ref not in refs:
			refs.append(ref)
	return refs


def _is_advance_line(doc, it, advance_item) -> bool:
	return bool(advance_item and it.item_code == advance_item and doc.get("fatoora_prepayments") and flt(it.net_amount) < 0 and not doc.get("is_return"))


def invoice_to_dict(doc, device, icv: int, pih: str) -> dict:
	"""ERPNext invoice -> neutral dict for zatca.ubl. All amounts positive (credit notes included)."""
	from .tax_setup import exemption_for, letter

	s = _settings()
	kind = detect_kind(doc, device)
	subtype = subtype_for(doc)
	base_rates = _rates(doc)
	show_discounts = (s.get("discount_mode") or "Net Price") == "Show Discounts"
	inclusive = _vat_inclusive(doc)
	advance_item = s.get("prepayment_item")

	lines, pre_by_cat, net_by_cat = [], {}, {}
	for it in doc.items:
		if _is_advance_line(doc, it, advance_item):
			continue  # replaced by the prepayment adjustment lines (KSA-26..34)
		i = len(lines) + 1
		pct = _line_pct(it, base_rates)
		qty = abs(flt(it.qty)) or 1
		net_amount = abs(flt(it.net_amount, 2))
		line = {"id": i, "name": it.item_name or it.item_code, "qty": qty, "uom_code": unit_code(it.get("uom") or it.get("stock_uom"))}
		if show_discounts:
			factor = 100 / (100 + pct) if (inclusive and pct > 0) else 1
			pre = abs(flt(it.amount)) * factor  # before the invoice discount, without VAT
			line_ext = flt(pre, 2)
			line.update(unit_price=pre / qty, line_ext=line_ext)
			gross = abs(flt(it.get("price_list_rate"))) * factor
			if gross and flt(it.get("price_list_rate")) > flt(it.rate) + 0.0001:
				line["gross_price"] = gross
		else:
			line_ext = net_amount
			line.update(unit_price=abs(flt(it.net_rate)), line_ext=net_amount)
		if pct > 0:
			line.update(tax_category="S", tax_percent=pct)
			key = ("S", pct, "")
		else:
			exemption = exemption_for(doc, it)
			if not exemption:
				frappe.throw(
					_("Row {0}: item {1} has 0% VAT. Select a ZATCA Exemption Reason (VATEX code) on the invoice, or set it on the tax template.").format(it.idx, it.item_code),
					title=_("ZATCA"),
				)
			cat, reason = VATEX.get(exemption, ("O", exemption))
			line.update(tax_category=cat, tax_percent=0, exemption_code=exemption, exemption_reason=reason)
			key = (cat, 0, exemption)
		pre_by_cat[key] = pre_by_cat.get(key, 0) + line_ext
		net_by_cat[key] = net_by_cat.get(key, 0) + net_amount
		lines.append(line)

	allowances = []
	if show_discounts:
		code = (doc.get("fatoora_discount_reason") or "95").split(" - ")[0].strip()
		for (cat, pct, ex), pre in pre_by_cat.items():
			amt = flt(flt(pre, 2) - flt(net_by_cat[(cat, pct, ex)], 2), 2)
			if amt >= 0.01:
				allowances.append({"amount": amt, "category": cat, "percent": pct, "exemption_code": ex,
					"reason": DISCOUNT_REASONS.get(code, "Discount"), "reason_code": code})

	charges = []
	charge_map = charge_accounts(doc.company)
	std_pct = flt(sum(base_rates.values()), 2)
	for t in doc.get("taxes") or []:
		cfg = charge_map.get(t.account_head)
		if not cfg:
			continue
		amt = abs(flt(t.get("tax_amount_after_discount_amount") or t.tax_amount, 2))
		if amt < 0.01:
			continue
		cat = letter(cfg.vat_category) or "S"
		code = cfg.exemption_code if cat != "S" else None
		charges.append({"amount": amt, "category": cat, "percent": std_pct if cat == "S" else 0, "exemption_code": code,
			"exemption_reason": VATEX.get(code or "", (None, None))[1], "reason_code": cfg.reason_code,
			"reason": cfg.reason or CHARGE_REASONS.get(cfg.reason_code, "Charge")})

	prepayments = []
	for r in doc.get("fatoora_prepayments") or []:
		prepayments.append({
			"id": r.prepayment_invoice, "uuid": r.get("prepayment_uuid"), "issue_date": str(r.prepayment_date) if r.get("prepayment_date") else None,
			"issue_time": str(get_time(r.prepayment_time).strftime("%H:%M:%S")) if r.get("prepayment_time") else None,
			"taxable": abs(flt(r.taxable_amount, 2)), "category": r.tax_category or "S", "percent": flt(r.tax_percent),
			"exemption_code": r.get("exemption_code"), "exemption_reason": VATEX.get(r.get("exemption_code") or "", (None, None))[1],
			"name": _("Advance payment {0}").format(r.prepayment_invoice),
		})

	rounding = 0
	if not cint(doc.get("disable_rounded_total")) and flt(doc.get("rounding_adjustment")):
		rounding = flt(doc.rounding_adjustment) * (-1 if flt(doc.grand_total) < 0 else 1)

	buyer = buyer_from_invoice(doc, prefer_arabic=(s.get("buyer_name_language") or "Arabic If Available") == "Arabic If Available")
	flags = flags_for(doc)
	if kind == "standard":
		_validate_standard_buyer(buyer, export=bool(flags.get("export")))

	posting_time = get_time(doc.posting_time or "00:00:00").strftime("%H:%M:%S")
	return {
		"id": doc.name,
		"uuid": doc.get("fatoora_uuid") or str(uuidlib.uuid4()),
		"issue_date": str(getdate(doc.posting_date)),
		"issue_time": posting_time,
		"type": kind,
		"subtype": subtype,
		"flags": flags,
		"currency": doc.currency or "SAR",
		"conversion_rate": flt(doc.conversion_rate) or 1,
		"icv": icv,
		"pih": pih,
		"billing_references": billing_references(doc),
		"instruction_note": (doc.get("fatoora_reason") or "").strip() or None,
		"payment_means_code": _payment_means(doc),
		"supply_date": str(getdate(doc.get("fatoora_supply_date") or doc.posting_date)),
		"supply_end_date": str(getdate(doc.fatoora_supply_end_date)) if doc.get("fatoora_supply_end_date") else None,
		"order_reference": (doc.get("po_no") or "").strip() or None,
		"contract_reference": (doc.get("fatoora_contract_reference") or "").strip() or None,
		"note": _retention_note(doc),
		"allowances": allowances,
		"charges": charges,
		"prepayments": prepayments,
		"rounding": rounding,
		"seller": seller_from_device(device),
		"buyer": buyer,
		"lines": lines,
	}


def _retention_note(doc):
	if flt(doc.get("fatoora_retention_amount")) > 0 and not doc.get("is_return"):
		from .retention import note

		return note(doc.get("fatoora_retention_percent"), doc.fatoora_retention_amount, doc.currency, doc.get("fatoora_retention_due_date"))
	return None


def charge_accounts(company) -> dict:
	from .monitor import settings

	return {r.account: r for r in settings().get("charge_accounts") or [] if r.company == company}


def _validate_standard_buyer(buyer, export=False):
	missing = []
	if not buyer.get("name"):
		missing.append(_("customer name"))
	if not export and not buyer.get("vat") and not buyer.get("id"):
		missing.append(_("VAT number or other ID (Customer > ZATCA ID)"))
	from .ksa_data import address_errors, party_id_error, vat_error

	if buyer.get("vat") and buyer.get("country", "SA") == "SA" and vat_error(buyer["vat"]):
		missing.append(vat_error(buyer["vat"]))
	if buyer.get("id") and party_id_error(buyer.get("id_scheme"), buyer["id"]):
		missing.append(party_id_error(buyer.get("id_scheme"), buyer["id"]))
	if buyer.get("country", "SA") == "SA":
		missing += address_errors(buyer)
	elif not (buyer.get("street") and buyer.get("city")):
		missing.append(_("street and city"))
	if missing:
		frappe.throw(
			_("A ZATCA standard (B2B) invoice needs the buyer's {0}. Complete the customer and address, or set Invoice Type to Simplified.").format(", ".join(missing)),
			title=_("ZATCA - buyer details missing"),
		)


# ------------------------------------------------------------------ self-billing (Purchase Invoice)
def seller_from_supplier(doc, prefer_arabic=True) -> dict:
	"""Self-billed invoice: the supplier is the seller."""
	sup = frappe.get_cached_doc("Supplier", doc.supplier)
	name = (prefer_arabic and sup.get("fatoora_supplier_name_ar")) or doc.get("supplier_name") or sup.supplier_name
	seller = {"name": name, "vat": (doc.get("tax_id") or sup.get("tax_id") or "").strip(), "crn": (sup.get("fatoora_crn") or "").strip() or None,
		"crn_scheme": "CRN", "country": "SA"}
	addr = doc.get("supplier_address") or sup.get("supplier_primary_address")
	if addr:
		a = frappe.get_cached_doc("Address", addr)
		seller.update(street=a.address_line1, building_no=a.get("fatoora_building_no"), additional_no=a.get("fatoora_additional_no"), district=a.get("fatoora_district"),
			city=a.city, postal_code=a.pincode, country=_country_code(a.country))
	return seller


def buyer_from_device(device) -> dict:
	"""Self-billed invoice: our company (the device's taxpayer) is the buyer."""
	s = seller_from_device(device)
	return {k: s.get(k) for k in ("name", "vat", "street", "building_no", "additional_no", "district", "city", "postal_code", "country")}


def purchase_vat_rates(doc) -> dict:
	"""Input VAT rate per account: 'On Net Total' rows that add tax, on the input VAT accounts
	(every such row when none are listed)."""
	from .tax_setup import input_vat_accounts

	accs = input_vat_accounts(doc.company)
	base = {}
	for t in doc.get("taxes") or []:
		if t.charge_type != "On Net Total" or (t.get("add_deduct_tax") or "Add") != "Add":
			continue
		if (accs and t.account_head in accs) or (not accs and (t.get("category") or "Total") != "Valuation"):
			base[t.account_head] = base.get(t.account_head, 0) + flt(t.rate)
	return base


def purchase_vat(doc) -> float:
	rates = purchase_vat_rates(doc)
	return abs(flt(sum(flt(t.get("tax_amount_after_discount_amount") if t.get("tax_amount_after_discount_amount") is not None else t.tax_amount)
		for t in doc.get("taxes") or [] if t.account_head in rates and (t.get("add_deduct_tax") or "Add") == "Add"), 2))


def purchase_to_dict(doc, device, icv: int, pih: str) -> dict:
	"""Self-billed Purchase Invoice -> neutral dict: standard invoice, self-billed flag, supplier as seller."""
	from .tax_setup import exemption_for

	base_rates = purchase_vat_rates(doc)
	lines = []
	for it in doc.items:
		pct = _line_pct(it, base_rates)
		qty = abs(flt(it.qty)) or 1
		net_amount = abs(flt(it.net_amount, 2))
		line = {"id": len(lines) + 1, "name": it.item_name or it.item_code, "qty": qty, "unit_price": abs(flt(it.net_rate)), "line_ext": net_amount,
			"uom_code": unit_code(it.get("uom") or it.get("stock_uom"))}
		if pct > 0:
			line.update(tax_category="S", tax_percent=pct)
		else:
			exemption = exemption_for(doc, it)
			if not exemption:
				frappe.throw(_("Row {0}: item {1} has 0% VAT. Select a ZATCA Exemption Reason on the invoice or its tax template.").format(it.idx, it.item_code), title=_("ZATCA"))
			cat, reason = VATEX.get(exemption, ("O", exemption))
			line.update(tax_category=cat, tax_percent=0, exemption_code=exemption, exemption_reason=reason)
		lines.append(line)
	rounding = 0
	if not cint(doc.get("disable_rounded_total")) and flt(doc.get("rounding_adjustment")):
		rounding = flt(doc.rounding_adjustment) * (-1 if flt(doc.grand_total) < 0 else 1)
	subtype = "credit" if doc.get("is_return") else "invoice"
	refs = [doc.return_against] if doc.get("return_against") else []
	return {
		"id": doc.name,
		"uuid": doc.get("fatoora_uuid") or str(uuidlib.uuid4()),
		"issue_date": str(getdate(doc.posting_date)),
		"issue_time": get_time(doc.posting_time or "00:00:00").strftime("%H:%M:%S"),
		"type": "standard",
		"subtype": subtype,
		"flags": {"self_billed": 1},
		"currency": doc.currency or "SAR",
		"conversion_rate": flt(doc.conversion_rate) or 1,
		"icv": icv,
		"pih": pih,
		"billing_references": refs,
		"instruction_note": (doc.get("fatoora_reason") or "").strip() or None,
		"payment_means_code": "30",
		"supply_date": str(getdate(doc.get("fatoora_supply_date") or doc.posting_date)),
		"order_reference": None,
		"contract_reference": None,
		"allowances": [], "charges": [], "prepayments": [],
		"rounding": rounding,
		"seller": seller_from_supplier(doc),
		"buyer": buyer_from_device(device),
		"lines": lines,
	}


def to_dict(doc, device, icv: int, pih: str) -> dict:
	if doc.doctype == "Purchase Invoice":
		return purchase_to_dict(doc, device, icv, pih)
	return invoice_to_dict(doc, device, icv, pih)
