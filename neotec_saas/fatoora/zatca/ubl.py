"""UBL 2.1 invoice builder for ZATCA Phase 2. Pure Python.

Input is a neutral dict (see ``build_unsigned`` docstring) so the same builder
serves Sales Invoice, POS Invoice and the compliance sample invoices.

The XML is generated *compact* (no whitespace between elements). That makes
the invoice hash deterministic: removing UBLExtensions / Signature / QR
leaves no stray whitespace text nodes.
"""

from collections import OrderedDict
from decimal import ROUND_HALF_UP, Decimal
from xml.sax.saxutils import escape

from .constants import INVOICE_TYPE_CODES, TRANSACTION_NAME, VATEX

TWO = Decimal("0.01")


def D(v) -> Decimal:
	return Decimal(str(v or 0))


def r2(v) -> Decimal:
	return D(v).quantize(TWO, rounding=ROUND_HALF_UP)


def fmt(v) -> str:
	return f"{r2(v):.2f}"


def e(v) -> str:
	return escape(str(v if v is not None else ""))


def _el(tag, value, **attrs):
	if value is None or value == "":
		return ""
	a = "".join(f' {k}="{e(v)}"' for k, v in attrs.items())
	return f"<{tag}{a}>{e(value)}</{tag}>"


def _address(p):
	parts = [
		_el("cbc:StreetName", p.get("street")),
		_el("cbc:AdditionalStreetName", p.get("additional_street")),
		_el("cbc:BuildingNumber", p.get("building_no")),
		_el("cbc:PlotIdentification", p.get("additional_no")),
		_el("cbc:CitySubdivisionName", p.get("district")),
		_el("cbc:CityName", p.get("city")),
		_el("cbc:PostalZone", p.get("postal_code")),
		_el("cbc:CountrySubentity", p.get("region")),
	]
	country = p.get("country") or "SA"
	return (
		"<cac:PostalAddress>"
		+ "".join(parts)
		+ f"<cac:Country><cbc:IdentificationCode>{e(country)}</cbc:IdentificationCode></cac:Country>"
		+ "</cac:PostalAddress>"
	)


def _party(p, is_seller):
	if not p or not (p.get("name") or p.get("vat")):
		return ""
	out = "<cac:Party>"
	pid, scheme = p.get("id"), p.get("id_scheme")
	if is_seller:
		pid, scheme = p.get("crn") or pid, p.get("crn_scheme") or scheme or "CRN"
	if pid and scheme:
		out += f'<cac:PartyIdentification><cbc:ID schemeID="{e(scheme)}">{e(pid)}</cbc:ID></cac:PartyIdentification>'
	if p.get("street") or p.get("city") or is_seller:
		out += _address(p)
	out += "<cac:PartyTaxScheme>"
	if p.get("vat"):
		out += f"<cbc:CompanyID>{e(p['vat'])}</cbc:CompanyID>"
	out += "<cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:PartyTaxScheme>"
	if p.get("name"):
		out += f"<cac:PartyLegalEntity><cbc:RegistrationName>{e(p['name'])}</cbc:RegistrationName></cac:PartyLegalEntity>"
	return out + "</cac:Party>"


def compute_totals(doc):
	"""Compute line + document totals from lines. Returns dict used by builder & QR."""
	lines = []
	groups = OrderedDict()
	for ln in doc["lines"]:
		cat = ln.get("tax_category") or "S"
		pct = D(ln.get("tax_percent")) if cat == "S" else Decimal("0")
		line_ext = r2(ln.get("line_ext") if ln.get("line_ext") is not None else D(ln["qty"]) * D(ln["unit_price"]))
		tax = r2(line_ext * pct / 100)
		lines.append({**ln, "tax_category": cat, "tax_percent": pct, "line_ext": line_ext, "tax_amount": tax})
		key = (cat, pct, ln.get("exemption_code") or "")
		g = groups.setdefault(key, {"taxable": Decimal("0"), "reason": ln.get("exemption_reason")})
		g["taxable"] += line_ext
	subtotals = []
	for (cat, pct, code), g in groups.items():
		reason = g["reason"] or (VATEX.get(code, (None, None))[1] if code else None)
		subtotals.append(
			{
				"category": cat,
				"percent": pct,
				"taxable": r2(g["taxable"]),
				"tax": r2(g["taxable"] * pct / 100),
				"code": code,
				"reason": reason,
			}
		)
	line_total = sum((ln["line_ext"] for ln in lines), Decimal("0"))
	allowance = r2(doc.get("allowance_total") or 0)
	tax_exclusive = r2(line_total - allowance)
	tax_total = sum((s["tax"] for s in subtotals), Decimal("0"))
	tax_inclusive = r2(tax_exclusive + tax_total)
	prepaid = r2(doc.get("prepaid") or 0)
	return {
		"lines": lines,
		"subtotals": subtotals,
		"line_total": r2(line_total),
		"allowance": allowance,
		"tax_exclusive": tax_exclusive,
		"tax_total": r2(tax_total),
		"tax_inclusive": tax_inclusive,
		"prepaid": prepaid,
		"payable": r2(tax_inclusive - prepaid),
	}


def build_unsigned(doc: dict) -> tuple:
	"""Build compact UBL XML (without UBLExtensions, without QR).

	doc keys: id, uuid, issue_date, issue_time, type ('standard'|'simplified'),
	subtype ('invoice'|'credit'|'debit'), currency, conversion_rate, icv, pih,
	billing_reference, instruction_note, payment_means_code, supply_date,
	seller{name,vat,crn,street,building_no,additional_no,district,city,postal_code,country},
	buyer{...same + id,id_scheme}, lines[{id,name,qty,uom_code,unit_price,line_ext,
	tax_category,tax_percent,exemption_code,exemption_reason}]

	Returns (xml_str, totals)
	"""
	t = compute_totals(doc)
	cur = doc.get("currency") or "SAR"
	rate = D(doc.get("conversion_rate") or 1)
	kind = doc.get("type", "simplified")
	sub = doc.get("subtype", "invoice")

	x = [
		'<?xml version="1.0" encoding="UTF-8"?>',
		'<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"'
		' xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"'
		' xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"'
		' xmlns:ext="urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2">',
		"<cbc:ProfileID>reporting:1.0</cbc:ProfileID>",
		_el("cbc:ID", doc["id"]),
		_el("cbc:UUID", doc["uuid"]),
		_el("cbc:IssueDate", doc["issue_date"]),
		_el("cbc:IssueTime", doc["issue_time"]),
		f'<cbc:InvoiceTypeCode name="{TRANSACTION_NAME[kind]}">{INVOICE_TYPE_CODES[sub]}</cbc:InvoiceTypeCode>',
		_el("cbc:Note", doc.get("note"), languageID="ar") if doc.get("note") else "",
		_el("cbc:DocumentCurrencyCode", cur),
		"<cbc:TaxCurrencyCode>SAR</cbc:TaxCurrencyCode>",
	]
	if sub in ("credit", "debit"):
		ref = doc.get("billing_reference") or "N/A"
		x.append(f"<cac:BillingReference><cac:InvoiceDocumentReference>{_el('cbc:ID', ref)}</cac:InvoiceDocumentReference></cac:BillingReference>")
	x.append(f"<cac:AdditionalDocumentReference><cbc:ID>ICV</cbc:ID><cbc:UUID>{int(doc['icv'])}</cbc:UUID></cac:AdditionalDocumentReference>")
	x.append(
		'<cac:AdditionalDocumentReference><cbc:ID>PIH</cbc:ID><cac:Attachment>'
		f'<cbc:EmbeddedDocumentBinaryObject mimeCode="text/plain">{e(doc["pih"])}</cbc:EmbeddedDocumentBinaryObject>'
		"</cac:Attachment></cac:AdditionalDocumentReference>"
	)
	if kind == "simplified":
		x.append(
			'<cac:AdditionalDocumentReference><cbc:ID>QR</cbc:ID><cac:Attachment>'
			'<cbc:EmbeddedDocumentBinaryObject mimeCode="text/plain">__QR__</cbc:EmbeddedDocumentBinaryObject>'
			"</cac:Attachment></cac:AdditionalDocumentReference>"
		)
	x.append(
		"<cac:Signature><cbc:ID>urn:oasis:names:specification:ubl:signature:Invoice</cbc:ID>"
		"<cbc:SignatureMethod>urn:oasis:names:specification:ubl:dsig:enveloped:xades</cbc:SignatureMethod></cac:Signature>"
	)
	x.append("<cac:AccountingSupplierParty>" + _party(doc["seller"], True) + "</cac:AccountingSupplierParty>")
	x.append("<cac:AccountingCustomerParty>" + _party(doc.get("buyer") or {}, False) + "</cac:AccountingCustomerParty>")
	x.append(f"<cac:Delivery>{_el('cbc:ActualDeliveryDate', doc.get('supply_date') or doc['issue_date'])}</cac:Delivery>")
	pm = f"<cac:PaymentMeans><cbc:PaymentMeansCode>{e(doc.get('payment_means_code') or '10')}</cbc:PaymentMeansCode>"
	if sub in ("credit", "debit"):
		pm += _el("cbc:InstructionNote", doc.get("instruction_note") or "Adjustment")
	x.append(pm + "</cac:PaymentMeans>")

	if t["allowance"] > 0:
		# document level discount on the dominant tax category
		s0 = t["subtotals"][0]
		x.append(
			"<cac:AllowanceCharge><cbc:ChargeIndicator>false</cbc:ChargeIndicator>"
			"<cbc:AllowanceChargeReason>discount</cbc:AllowanceChargeReason>"
			f'<cbc:Amount currencyID="{cur}">{fmt(t["allowance"])}</cbc:Amount>'
			f'<cac:TaxCategory><cbc:ID schemeID="UN/ECE 5305" schemeAgencyID="6">{s0["category"]}</cbc:ID>'
			f'<cbc:Percent>{fmt(s0["percent"])}</cbc:Percent>'
			'<cac:TaxScheme><cbc:ID schemeID="UN/ECE 5153" schemeAgencyID="6">VAT</cbc:ID></cac:TaxScheme></cac:TaxCategory>'
			"</cac:AllowanceCharge>"
		)

	# TaxTotal 1: in document currency with subtotals
	tt = f'<cac:TaxTotal><cbc:TaxAmount currencyID="{cur}">{fmt(t["tax_total"])}</cbc:TaxAmount>'
	for s in t["subtotals"]:
		tt += (
			"<cac:TaxSubtotal>"
			f'<cbc:TaxableAmount currencyID="{cur}">{fmt(s["taxable"])}</cbc:TaxableAmount>'
			f'<cbc:TaxAmount currencyID="{cur}">{fmt(s["tax"])}</cbc:TaxAmount>'
			f'<cac:TaxCategory><cbc:ID schemeID="UN/ECE 5305" schemeAgencyID="6">{s["category"]}</cbc:ID>'
			f'<cbc:Percent>{fmt(s["percent"])}</cbc:Percent>'
		)
		if s["category"] != "S":
			tt += _el("cbc:TaxExemptionReasonCode", s["code"]) + _el("cbc:TaxExemptionReason", s["reason"])
		tt += '<cac:TaxScheme><cbc:ID schemeID="UN/ECE 5153" schemeAgencyID="6">VAT</cbc:ID></cac:TaxScheme></cac:TaxCategory></cac:TaxSubtotal>'
	tt += "</cac:TaxTotal>"
	x.append(tt)
	# TaxTotal 2: tax amount in SAR (accounting currency)
	x.append(f'<cac:TaxTotal><cbc:TaxAmount currencyID="SAR">{fmt(t["tax_total"] * rate)}</cbc:TaxAmount></cac:TaxTotal>')

	x.append(
		"<cac:LegalMonetaryTotal>"
		f'<cbc:LineExtensionAmount currencyID="{cur}">{fmt(t["line_total"])}</cbc:LineExtensionAmount>'
		f'<cbc:TaxExclusiveAmount currencyID="{cur}">{fmt(t["tax_exclusive"])}</cbc:TaxExclusiveAmount>'
		f'<cbc:TaxInclusiveAmount currencyID="{cur}">{fmt(t["tax_inclusive"])}</cbc:TaxInclusiveAmount>'
		f'<cbc:AllowanceTotalAmount currencyID="{cur}">{fmt(t["allowance"])}</cbc:AllowanceTotalAmount>'
		f'<cbc:PrepaidAmount currencyID="{cur}">{fmt(t["prepaid"])}</cbc:PrepaidAmount>'
		f'<cbc:PayableAmount currencyID="{cur}">{fmt(t["payable"])}</cbc:PayableAmount>'
		"</cac:LegalMonetaryTotal>"
	)

	for i, ln in enumerate(t["lines"], start=1):
		qty = D(ln.get("qty") or 1)
		price = D(ln.get("unit_price")) if ln.get("unit_price") is not None else (ln["line_ext"] / qty if qty else 0)
		price_s = f"{Decimal(price).quantize(Decimal('0.000001'), rounding=ROUND_HALF_UP).normalize():f}"
		pct_el = "" if ln["tax_category"] == "O" else f"<cbc:Percent>{fmt(ln['tax_percent'])}</cbc:Percent>"
		x.append(
			"<cac:InvoiceLine>"
			f"<cbc:ID>{e(ln.get('id') or i)}</cbc:ID>"
			f'<cbc:InvoicedQuantity unitCode="{e(ln.get("uom_code") or "PCE")}">{qty.normalize():f}</cbc:InvoicedQuantity>'
			f'<cbc:LineExtensionAmount currencyID="{cur}">{fmt(ln["line_ext"])}</cbc:LineExtensionAmount>'
			f'<cac:TaxTotal><cbc:TaxAmount currencyID="{cur}">{fmt(ln["tax_amount"])}</cbc:TaxAmount>'
			f'<cbc:RoundingAmount currencyID="{cur}">{fmt(ln["line_ext"] + ln["tax_amount"])}</cbc:RoundingAmount></cac:TaxTotal>'
			f"<cac:Item>{_el('cbc:Name', ln.get('name') or 'Item')}"
			f"<cac:ClassifiedTaxCategory><cbc:ID>{ln['tax_category']}</cbc:ID>{pct_el}"
			"<cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:ClassifiedTaxCategory></cac:Item>"
			f'<cac:Price><cbc:PriceAmount currencyID="{cur}">{price_s}</cbc:PriceAmount></cac:Price>'
			"</cac:InvoiceLine>"
		)
	x.append("</Invoice>")
	return "".join(x[:1]) + "\n" + "".join(x[1:]), t
