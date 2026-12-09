"""Map an ERPNext Sales Invoice / POS Invoice to the neutral dict used by zatca.ubl."""

import json
import uuid as uuidlib

import frappe
from frappe import _
from frappe.utils import flt, get_time, getdate

from .uom import unit_code
from .zatca.constants import PAYMENT_MEANS, VATEX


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


def buyer_from_invoice(doc) -> dict:
	cust = frappe.get_cached_doc("Customer", doc.customer) if doc.get("customer") else None
	buyer = {"name": doc.get("customer_name") or (cust and cust.customer_name)}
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
	if device.b2b_rule == "Customer Type is Company":
		return "standard" if (cust and cust.customer_type == "Company" and vat) else "simplified"
	return "standard" if vat else "simplified"


def _rates(doc):
	base = {}
	for t in doc.get("taxes") or []:
		if t.charge_type == "On Net Total":
			base[t.account_head] = base.get(t.account_head, 0) + flt(t.rate)
	return base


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


def invoice_to_dict(doc, device, icv: int, pih: str) -> dict:
	kind = detect_kind(doc, device)
	subtype = "credit" if doc.get("is_return") else ("debit" if doc.get("is_debit_note") else "invoice")
	base_rates = _rates(doc)
	exemption = doc.get("fatoora_exemption_code") or ""
	lines = []
	for i, it in enumerate(doc.items, start=1):
		rates = dict(base_rates)
		if it.get("item_tax_rate"):
			try:
				for acc, r in json.loads(it.item_tax_rate).items():
					if acc in rates:
						rates[acc] = flt(r)
			except ValueError:
				pass
		pct = flt(sum(rates.values()), 2)
		line = {
			"id": i,
			"name": it.item_name or it.item_code,
			"qty": abs(flt(it.qty)) or 1,
			"unit_price": abs(flt(it.net_rate)),
			"line_ext": abs(flt(it.net_amount, 2)),
			"uom_code": unit_code(it.get("uom") or it.get("stock_uom")),
		}
		if pct > 0:
			line.update(tax_category="S", tax_percent=pct)
		else:
			if not exemption:
				frappe.throw(
					_("Row {0}: item {1} has 0% VAT. Select a ZATCA Exemption Reason (VATEX code) on the invoice.").format(i, it.item_code),
					title=_("ZATCA"),
				)
			cat, reason = VATEX.get(exemption, ("O", exemption))
			line.update(tax_category=cat, tax_percent=0, exemption_code=exemption, exemption_reason=reason)
		lines.append(line)

	buyer = buyer_from_invoice(doc)
	if kind == "standard":
		_validate_standard_buyer(buyer)

	posting_time = get_time(doc.posting_time or "00:00:00").strftime("%H:%M:%S")
	return {
		"id": doc.name,
		"uuid": doc.get("fatoora_uuid") or str(uuidlib.uuid4()),
		"issue_date": str(getdate(doc.posting_date)),
		"issue_time": posting_time,
		"type": kind,
		"subtype": subtype,
		"currency": doc.currency or "SAR",
		"conversion_rate": flt(doc.conversion_rate) or 1,
		"icv": icv,
		"pih": pih,
		"billing_reference": doc.get("return_against"),
		"instruction_note": doc.get("fatoora_reason") or doc.get("remarks") or ("Return" if subtype == "credit" else "Adjustment"),
		"payment_means_code": _payment_means(doc),
		"supply_date": str(getdate(doc.get("posting_date"))),
		"seller": seller_from_device(device),
		"buyer": buyer,
		"lines": lines,
	}


def _validate_standard_buyer(buyer):
	missing = []
	if not buyer.get("name"):
		missing.append(_("customer name"))
	if not buyer.get("vat") and not buyer.get("id"):
		missing.append(_("VAT number or other ID (Customer > ZATCA ID)"))
	if buyer.get("country", "SA") == "SA":
		for key, label in (
			("street", _("street (Address Line 1)")),
			("building_no", _("building number")),
			("district", _("district")),
			("city", _("city")),
			("postal_code", _("postal code")),
		):
			if not buyer.get(key):
				missing.append(label)
	if missing:
		frappe.throw(
			_("A ZATCA standard (B2B) invoice needs the buyer's {0}. Complete the customer and address, or set Invoice Type to Simplified.").format(", ".join(missing)),
			title=_("ZATCA - buyer details missing"),
		)
