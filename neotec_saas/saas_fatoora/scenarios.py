"""Invoice scenarios ZATCA treats specially: invoice kind flags (KSA-2), supply dates, credit and
debit note references, advance payment (386) invoices and their deduction, and profit margin
scheme invoices. Checked on save; strict checks on submit so mistakes never reach ZATCA."""

from lxml import etree

import frappe
from frappe import _
from frappe.utils import cint, flt, get_datetime, getdate, nowdate

from .monitor import settings
from .zatca.rules import NS

FINAL_OK = ("Cleared", "Cleared with Warnings", "Reported", "Reported with Warnings")


# ------------------------------------------------------------------ pure helpers
def flag_errors(kind: str, flags: dict) -> list:
	out = []
	if kind == "simplified" and flags.get("export"):
		out.append(_("An export invoice must be a standard (B2B) invoice"))
	if flags.get("summary") and not flags.get("_has_dates"):
		out.append(_("A summary invoice needs the Supply Date and the Supply End Date"))
	return out


def prepayment_from_xml(xml: str) -> dict:
	"""VAT category, rate, exemption code and taxable amount of a signed advance invoice."""
	root = etree.fromstring(xml.encode() if isinstance(xml, str) else xml)
	sub = root.find("cac:TaxTotal/cac:TaxSubtotal", NS)
	cat = sub.find("cac:TaxCategory/cbc:ID", NS).text if sub is not None else "S"
	pct = flt(sub.find("cac:TaxCategory/cbc:Percent", NS).text) if sub is not None else 15
	code = sub.find("cac:TaxCategory/cbc:TaxExemptionReasonCode", NS) if sub is not None else None
	total = root.find("cac:LegalMonetaryTotal/cbc:TaxExclusiveAmount", NS)
	return {"category": cat, "percent": pct, "exemption_code": code.text if code is not None else None,
		"taxable": flt(total.text) if total is not None else 0, "categories": len(root.findall("cac:TaxTotal/cac:TaxSubtotal", NS))}


def seller_errors(seller: dict) -> list:
	"""Missing or invalid supplier data for a self-billed invoice (the supplier is the seller)."""
	from .ksa_data import address_errors
	from .utils import is_valid_vat

	out = []
	if not seller.get("name"):
		out.append(_("supplier name"))
	if not is_valid_vat(seller.get("vat") or ""):
		out.append(_("VAT number (15 digits, starting and ending with 3)"))
	from .ksa_data import party_id_error

	if not seller.get("crn"):
		out.append(_("commercial registration (10 digits)"))
	elif party_id_error(seller.get("crn_scheme") or "CRN", seller["crn"]):
		out.append(party_id_error(seller.get("crn_scheme") or "CRN", seller["crn"]))
	return out + address_errors(seller)


# ------------------------------------------------------------------ hooks
def validate_purchase(doc, method=None):
	"""Purchase Invoice: self-billing checks."""
	if cint(doc.get("fatoora_self_billed")) and cint(doc.get("fatoora_customs_import")):
		frappe.throw(_("An invoice from the customs authority cannot be self-billed"), title=_("ZATCA"))
	if not cint(doc.get("fatoora_self_billed")):
		return
	if not cint(frappe.get_cached_value("Supplier", doc.supplier, "fatoora_self_billing")):
		frappe.throw(_("Supplier {0} has no self-billing agreement. Tick it on the Supplier first.").format(doc.supplier), title=_("ZATCA"))
	from .mapper import seller_from_supplier

	missing = seller_errors(seller_from_supplier(doc))
	if missing:
		frappe.throw(_("A self-billed invoice needs the supplier's {0}. Complete the supplier and its address.").format(", ".join(missing)),
			title=_("ZATCA - supplier details missing"))
	if doc.get("is_return"):
		from .ksa_data import reason_error

		err = reason_error(doc.get("fatoora_reason"))
		if err:
			frappe.throw(err, title=_("ZATCA - Credit Note Reason"))
	if any((t.get("add_deduct_tax") or "Add") == "Deduct" for t in doc.get("taxes") or []):
		frappe.throw(_("A reverse charge purchase cannot be self-billed. Self-billing is for VAT-registered suppliers in the Kingdom."), title=_("ZATCA"))
	if cint(doc.docstatus) == 1:
		if getdate(doc.posting_date) > getdate(nowdate()):
			frappe.throw(_("ZATCA does not accept invoices dated in the future. Change the posting date to today or earlier."), title=_("ZATCA"))
		if doc.get("is_return") and not doc.get("return_against"):
			frappe.throw(_("A self-billed credit note must reference the original self-billed invoice (Return Against)"), title=_("ZATCA"))
		if doc.get("is_return") and doc.get("return_against") and not cint(frappe.db.get_value("Purchase Invoice", doc.return_against, "fatoora_self_billed")):
			frappe.throw(_("{0} was not a self-billed invoice").format(doc.return_against), title=_("ZATCA"))


def validate_invoice(doc, method=None):
	from .tax_setup import _company_uses_zatca

	if not _company_uses_zatca(doc.company):
		if cint(doc.get("fatoora_is_prepayment")) or doc.get("fatoora_prepayments"):
			frappe.throw(_("This company has no ZATCA device, so advance payment invoices cannot be used"))
		return
	s = settings()
	submitting = cint(doc.docstatus) == 1

	if cint(doc.get("fatoora_pmm")):
		if not cint(s.get("allow_pmm")):
			frappe.throw(_("Profit margin scheme invoices are not enabled in Fatoora Settings"))
		return  # not sent to ZATCA; nothing else to check

	# ---- kind flags
	if cint(doc.get("fatoora_export")) and (doc.get("fatoora_invoice_type") or "Auto") == "Auto":
		doc.fatoora_invoice_type = "Standard"
	from .mapper import detect_kind, flags_for
	from .utils import get_device

	device = get_device(doc.company, doc.get("pos_profile"), doc.get("branch"), doc.get("cost_center"), doc.get("owner"))
	if device and not device.phase.startswith("Phase 1"):
		flags = flags_for(doc)
		flags["_has_dates"] = bool(doc.get("fatoora_supply_date") and doc.get("fatoora_supply_end_date"))
		errs = flag_errors(detect_kind(doc, device), flags)
		if errs:
			frappe.throw("<br>".join(errs), title=_("ZATCA"))
		if cint(doc.get("fatoora_export")) and submitting and any(flt(t.tax_amount) for t in doc.get("taxes") or []):
			frappe.msgprint(_("This export invoice charges VAT. Exports are normally zero rated (VATEX-SA-32 goods, VATEX-SA-33 services)."),
				indicator="orange", title=_("ZATCA"))

	# ---- dates
	if doc.get("fatoora_supply_end_date") and getdate(doc.fatoora_supply_end_date) < getdate(doc.get("fatoora_supply_date") or doc.posting_date):
		frappe.throw(_("Supply End Date cannot be before the Supply Date"), title=_("ZATCA"))
	if submitting and getdate(doc.posting_date) > getdate(nowdate()):
		frappe.throw(_("ZATCA does not accept invoices dated in the future. Change the posting date to today or earlier."), title=_("ZATCA"))

	# ---- credit / debit notes: a real reason is mandatory (KSA-10)
	from .ksa_data import address_errors, from_address_doc, is_saudi, reason_error

	if (doc.get("is_return") or doc.get("is_debit_note")) and not cint(doc.get("is_consolidated")):
		if doc.doctype == "POS Invoice" and not (doc.get("fatoora_reason") or "").strip():
			doc.fatoora_reason = s.get("pos_return_reason") or "Goods returned by the customer / إرجاع بضاعة من العميل"
		err = reason_error(doc.get("fatoora_reason"))
		if err:
			frappe.throw(err, title=_("ZATCA - Credit / Debit Note Reason"))

	# ---- the customer's ZATCA type and IDs (customers saved before v1.4.4 are checked here)
	if submitting and doc.get("customer"):
		from .ksa_data import INDIVIDUAL, customer_errors, infer_buyer_type

		cust = frappe.get_cached_doc("Customer", doc.customer)
		caddr = cust.get("customer_primary_address")
		foreign = bool(caddr) and not is_saudi(frappe.db.get_value("Address", caddr, "country"))
		btype = cust.get("fatoora_buyer_type") or infer_buyer_type(cust.get("customer_type"), doc.get("tax_id") or cust.get("tax_id"), foreign)
		problems = customer_errors(btype, doc.get("tax_id") or cust.get("tax_id"), cust.get("fatoora_id_scheme"), cust.get("fatoora_id_number"))
		if problems:
			frappe.throw(_("Customer {0} ({1}) is not complete for ZATCA:").format(doc.customer, _(btype)) + "<br>" + "<br>".join(problems),
				title=_("ZATCA - customer details"))
		if btype != INDIVIDUAL and device and not device.phase.startswith("Phase 1"):
			kind = detect_kind(doc, device)
			if kind == "simplified" and (doc.get("fatoora_invoice_type") or "Auto") != "Simplified":
				frappe.throw(_("Customer {0} is a {1}, but device {2} only issues simplified (B2C) invoices. Use a device that issues standard invoices.").format(
					doc.customer, _(btype), device.name), title=_("ZATCA - invoice type"))

	# ---- buyer's national address: complete whenever an address is on the invoice
	if submitting and doc.get("customer"):
		addr = doc.get("customer_address") or frappe.get_cached_value("Customer", doc.customer, "customer_primary_address")
		if addr:
			a = frappe.get_doc("Address", addr)
			if is_saudi(a.country):
				missing = address_errors(from_address_doc(a))
				if missing:
					frappe.throw(_("The customer's address {0} needs the national address for ZATCA: {1}.").format(addr, ", ".join(missing)),
						title=_("ZATCA - buyer address incomplete"))

	if doc.get("is_return") or doc.get("is_debit_note"):
		legacy = [r for r in doc.get("fatoora_billing_references") or [] if not r.get("reference_invoice") and r.get("legacy_invoice_no")]
		if legacy and not cint(s.get("allow_legacy_credit_notes")):
			frappe.throw(_("Credit notes for invoices outside ERPNext are not enabled in Fatoora Settings"), title=_("ZATCA"))
		for r in doc.get("fatoora_billing_references") or []:
			if not r.get("reference_invoice") and not (r.get("legacy_invoice_no") or "").strip():
				frappe.throw(_("Row {0} of Original Invoices: choose an invoice or enter the number of an invoice outside ERPNext").format(r.idx))
		from .mapper import billing_references

		if submitting and not billing_references(doc):
			frappe.throw(_("A ZATCA credit or debit note must reference the original invoice. Set Return Against, or add it under Original Invoices."), title=_("ZATCA"))
		if cint(doc.get("fatoora_is_prepayment")):
			frappe.throw(_("A credit note cannot be an advance payment invoice"))

	# ---- advance payments
	if cint(doc.get("fatoora_is_prepayment")) and doc.get("fatoora_prepayments"):
		frappe.throw(_("An advance payment invoice cannot deduct another advance"), title=_("ZATCA"))
	if doc.get("fatoora_prepayments"):
		_validate_prepayments(doc, s, submitting)


def _validate_prepayments(doc, s, submitting):
	if doc.doctype != "Sales Invoice":
		frappe.throw(_("Advance payments can only be deducted on a Sales Invoice"))
	if not s.get("prepayment_item"):
		frappe.throw(_("Set the Advance Payment Item in Fatoora Settings before deducting advances"), title=_("ZATCA"))
	seen = set()
	total = 0.0
	for r in doc.fatoora_prepayments:
		if r.prepayment_invoice in seen:
			frappe.throw(_("Advance invoice {0} is listed twice").format(r.prepayment_invoice))
		seen.add(r.prepayment_invoice)
		adv = frappe.db.get_value("Sales Invoice", r.prepayment_invoice,
			["docstatus", "company", "customer", "currency", "fatoora_is_prepayment", "fatoora_status", "fatoora_invoice", "fatoora_uuid",
				"posting_date", "posting_time"], as_dict=True)
		if not adv or adv.docstatus != 1 or not cint(adv.fatoora_is_prepayment):
			frappe.throw(_("{0} is not a submitted advance payment invoice").format(r.prepayment_invoice))
		if adv.company != doc.company or adv.customer != doc.customer:
			frappe.throw(_("Advance invoice {0} belongs to another company or customer").format(r.prepayment_invoice))
		if adv.currency != doc.currency:
			frappe.throw(_("Advance invoice {0} is in {1}; this invoice is in {2}").format(r.prepayment_invoice, adv.currency, doc.currency))
		if adv.fatoora_status not in FINAL_OK:
			frappe.throw(_("Advance invoice {0} is not yet accepted by ZATCA ({1})").format(r.prepayment_invoice, adv.fatoora_status or "-"))
		from .xml_store import restore

		xml = restore(frappe.db.get_value("Fatoora Invoice", adv.fatoora_invoice, "signed_xml") or "")
		info = prepayment_from_xml(xml) if xml else {"category": "S", "percent": 15, "taxable": 0, "exemption_code": None, "categories": 1}
		if info["categories"] > 1:
			frappe.throw(_("Advance invoice {0} has more than one VAT category; deduct it in separate advance invoices per category").format(r.prepayment_invoice))
		used = flt(frappe.db.sql(
			"""select sum(p.taxable_amount) from `tabFatoora Prepayment Adjustment` p join `tabSales Invoice` si on si.name = p.parent
			where p.prepayment_invoice = %s and si.docstatus = 1 and si.name != %s and p.parenttype = 'Sales Invoice'""",
			(r.prepayment_invoice, doc.name))[0][0])
		remaining = flt(info["taxable"] - used, 2)
		if not flt(r.taxable_amount):
			r.taxable_amount = remaining
		if flt(r.taxable_amount) <= 0 or flt(r.taxable_amount) > remaining + 0.005:
			frappe.throw(_("Advance invoice {0}: you can deduct up to {1} (excl. VAT)").format(r.prepayment_invoice, remaining), title=_("ZATCA"))
		dt = get_datetime(f"{adv.posting_date} {adv.posting_time or '00:00:00'}")
		r.update({
			"tax_category": info["category"], "tax_percent": info["percent"], "exemption_code": info["exemption_code"],
			"tax_amount": flt(flt(r.taxable_amount) * info["percent"] / 100, 2), "remaining_amount": remaining,
			"prepayment_uuid": adv.fatoora_uuid, "prepayment_date": dt.date(), "prepayment_time": dt.time(),
		})
		total += flt(r.taxable_amount)
	adv_item = s.get("prepayment_item")
	deducted = sum(abs(flt(it.net_amount)) for it in doc.items if it.item_code == adv_item and flt(it.net_amount) < 0)
	if submitting and abs(deducted - total) > 0.05:
		frappe.throw(
			_("Add the advance item {0} with a negative amount of {1} (excl. VAT) to the items so the invoice total matches the deduction. Currently {2}.").format(
				adv_item, frappe.format(total, {"fieldtype": "Currency"}), frappe.format(deducted, {"fieldtype": "Currency"})),
			title=_("ZATCA - advance deduction"),
		)
