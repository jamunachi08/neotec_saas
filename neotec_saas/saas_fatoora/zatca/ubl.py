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

from .constants import INVOICE_TYPE_CODES, VATEX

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


TAX_SCHEME = '<cac:TaxScheme><cbc:ID schemeID="UN/ECE 5153" schemeAgencyID="6">VAT</cbc:ID></cac:TaxScheme>'


def transaction_code(kind: str, flags: dict | None = None) -> str:
	"""KSA-2: NN + third party, nominal, export, summary, self-billed (each 0/1)."""
	f = flags or {}
	bits = "".join("1" if f.get(k) else "0" for k in ("third_party", "nominal", "export", "summary", "self_billed"))
	return ("01" if kind == "standard" else "02") + bits


def _cat_key(cat, pct):
	return (cat or "S", D(pct) if (cat or "S") == "S" else Decimal("0"))


def compute_totals(doc):
	"""Compute line + document totals. Returns dict used by builder, QR and validator.

	Document allowances / charges (lists of {amount, category, percent, exemption_code, reason, reason_code})
	change the taxable amount of their VAT category. Prepayment lines (prepayments) do not count in
	the line totals; their taxable + VAT is the PrepaidAmount (BR-KSA-80).
	"""
	lines = []
	groups = OrderedDict()

	def group(cat, pct, code="", reason=None):
		key = (*_cat_key(cat, pct), code or "")
		return groups.setdefault(key, {"taxable": Decimal("0"), "reason": reason})

	for ln in doc["lines"]:
		cat = ln.get("tax_category") or "S"
		pct = D(ln.get("tax_percent")) if cat == "S" else Decimal("0")
		line_ext = r2(ln.get("line_ext") if ln.get("line_ext") is not None else D(ln["qty"]) * D(ln["unit_price"]))
		tax = r2(line_ext * pct / 100)
		lines.append({**ln, "tax_category": cat, "tax_percent": pct, "line_ext": line_ext, "tax_amount": tax})
		group(cat, pct, ln.get("exemption_code"), ln.get("exemption_reason"))["taxable"] += line_ext

	allowances, charges = [], []
	legacy = r2(doc.get("allowance_total") or 0)
	src_allow = list(doc.get("allowances") or [])
	if legacy > 0 and not src_allow and lines:
		src_allow = [{"amount": legacy, "category": lines[0]["tax_category"], "percent": lines[0]["tax_percent"],
			"exemption_code": lines[0].get("exemption_code"), "reason": "Discount", "reason_code": "95"}]
	for src, out, sign in ((src_allow, allowances, -1), (doc.get("charges") or [], charges, 1)):
		for a in src:
			amt = r2(a.get("amount"))
			if amt <= 0:
				continue
			cat, pct = _cat_key(a.get("category"), a.get("percent"))
			g = group(cat, pct, a.get("exemption_code"), a.get("exemption_reason"))
			g["taxable"] += sign * amt
			out.append({**a, "amount": amt, "category": cat, "percent": pct})

	subtotals = []
	for (cat, pct, code), g in groups.items():
		reason = g["reason"] or (VATEX.get(code, (None, None))[1] if code else None)
		subtotals.append({"category": cat, "percent": pct, "taxable": r2(g["taxable"]), "tax": r2(g["taxable"] * pct / 100),
			"code": code, "reason": reason})

	prepay = []
	for p in doc.get("prepayments") or []:
		cat, pct = _cat_key(p.get("category"), p.get("percent"))
		taxable = r2(p.get("taxable"))
		prepay.append({**p, "category": cat, "percent": pct, "taxable": taxable, "tax": r2(taxable * pct / 100)})

	line_total = r2(sum((ln["line_ext"] for ln in lines), Decimal("0")))
	allowance = r2(sum((a["amount"] for a in allowances), Decimal("0")))
	charge = r2(sum((c["amount"] for c in charges), Decimal("0")))
	tax_exclusive = r2(line_total - allowance + charge)
	tax_total = r2(sum((s["tax"] for s in subtotals), Decimal("0")))
	tax_inclusive = r2(tax_exclusive + tax_total)
	prepaid = r2(sum((p["taxable"] + p["tax"] for p in prepay), Decimal("0"))) if prepay else r2(doc.get("prepaid") or 0)
	rounding = r2(doc.get("rounding") or 0)
	return {
		"lines": lines, "subtotals": subtotals, "allowances": allowances, "charges": charges, "prepayments": prepay,
		"line_total": line_total, "allowance": allowance, "charge": charge, "tax_exclusive": tax_exclusive,
		"tax_total": tax_total, "tax_inclusive": tax_inclusive, "prepaid": prepaid, "rounding": rounding,
		"payable": r2(tax_inclusive - prepaid + rounding),
	}


def _tax_category(cat, pct, code=None, reason=None, with_reason=True):
	out = f'<cac:TaxCategory><cbc:ID schemeID="UN/ECE 5305" schemeAgencyID="6">{cat}</cbc:ID><cbc:Percent>{fmt(pct)}</cbc:Percent>'
	if with_reason and cat != "S":
		out += _el("cbc:TaxExemptionReasonCode", code) + _el("cbc:TaxExemptionReason", reason or (VATEX.get(code or "", (None, None))[1]))
	return out + TAX_SCHEME + "</cac:TaxCategory>"


def _num6(v) -> str:
	return f"{Decimal(v).quantize(Decimal('0.000001'), rounding=ROUND_HALF_UP).normalize():f}"


def build_unsigned(doc: dict) -> tuple:
	"""Build compact UBL XML (without UBLExtensions, without QR).

	doc keys: id, uuid, issue_date, issue_time, type ('standard'|'simplified'),
	subtype ('invoice'|'credit'|'debit'|'prepayment'), flags{third_party,nominal,export,summary,self_billed},
	currency, conversion_rate, icv, pih, billing_references[str] (or billing_reference), instruction_note,
	payment_means_code, supply_date, supply_end_date, order_reference, contract_reference,
	allowances[...], charges[...], prepayments[{id, issue_date, issue_time, uuid, taxable, category, percent,
	exemption_code, name}], rounding,
	seller{name,vat,crn,street,building_no,additional_no,district,city,postal_code,country},
	buyer{...same + id,id_scheme}, lines[{id,name,qty,uom_code,unit_price,line_ext,gross_price,
	tax_category,tax_percent,exemption_code,exemption_reason}]

	Returns (xml_str, totals)
	"""
	t = compute_totals(doc)
	cur = doc.get("currency") or "SAR"
	rate = D(doc.get("conversion_rate") or 1)
	kind = doc.get("type", "simplified")
	sub = doc.get("subtype", "invoice")
	refs = [r for r in (doc.get("billing_references") or ([doc["billing_reference"]] if doc.get("billing_reference") else [])) if r]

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
		f'<cbc:InvoiceTypeCode name="{transaction_code(kind, doc.get("flags"))}">{INVOICE_TYPE_CODES[sub]}</cbc:InvoiceTypeCode>',
		_el("cbc:Note", doc.get("note"), languageID="ar") if doc.get("note") else "",
		_el("cbc:DocumentCurrencyCode", cur),
		"<cbc:TaxCurrencyCode>SAR</cbc:TaxCurrencyCode>",
	]
	if doc.get("order_reference"):
		x.append(f"<cac:OrderReference>{_el('cbc:ID', doc['order_reference'])}</cac:OrderReference>")
	if sub in ("credit", "debit"):
		for ref in refs or ["N/A"]:
			x.append(f"<cac:BillingReference><cac:InvoiceDocumentReference>{_el('cbc:ID', ref)}</cac:InvoiceDocumentReference></cac:BillingReference>")
	if doc.get("contract_reference"):
		x.append(f"<cac:ContractDocumentReference>{_el('cbc:ID', doc['contract_reference'])}</cac:ContractDocumentReference>")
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
	x.append(
		"<cac:Delivery>" + _el("cbc:ActualDeliveryDate", doc.get("supply_date") or doc["issue_date"])
		+ _el("cbc:LatestDeliveryDate", doc.get("supply_end_date")) + "</cac:Delivery>"
	)
	pm = f"<cac:PaymentMeans><cbc:PaymentMeansCode>{e(doc.get('payment_means_code') or '10')}</cbc:PaymentMeansCode>"
	if sub in ("credit", "debit"):
		pm += _el("cbc:InstructionNote", doc.get("instruction_note"))  # no default: a missing reason must be caught, not invented
	x.append(pm + "</cac:PaymentMeans>")

	for indicator, items in (("false", t["allowances"]), ("true", t["charges"])):
		for a in items:
			x.append(
				f"<cac:AllowanceCharge><cbc:ChargeIndicator>{indicator}</cbc:ChargeIndicator>"
				+ _el("cbc:AllowanceChargeReasonCode", a.get("reason_code"))
				+ _el("cbc:AllowanceChargeReason", a.get("reason") or ("Discount" if indicator == "false" else "Charge"))
				+ f'<cbc:Amount currencyID="{cur}">{fmt(a["amount"])}</cbc:Amount>'
				+ _tax_category(a["category"], a["percent"], with_reason=False)
				+ "</cac:AllowanceCharge>"
			)

	tt = f'<cac:TaxTotal><cbc:TaxAmount currencyID="{cur}">{fmt(t["tax_total"])}</cbc:TaxAmount>'
	for s in t["subtotals"]:
		tt += (
			"<cac:TaxSubtotal>"
			f'<cbc:TaxableAmount currencyID="{cur}">{fmt(s["taxable"])}</cbc:TaxableAmount>'
			f'<cbc:TaxAmount currencyID="{cur}">{fmt(s["tax"])}</cbc:TaxAmount>'
			+ _tax_category(s["category"], s["percent"], s["code"], s["reason"])
			+ "</cac:TaxSubtotal>"
		)
	x.append(tt + "</cac:TaxTotal>")
	x.append(f'<cac:TaxTotal><cbc:TaxAmount currencyID="SAR">{fmt(t["tax_total"] * rate)}</cbc:TaxAmount></cac:TaxTotal>')

	x.append(
		"<cac:LegalMonetaryTotal>"
		f'<cbc:LineExtensionAmount currencyID="{cur}">{fmt(t["line_total"])}</cbc:LineExtensionAmount>'
		f'<cbc:TaxExclusiveAmount currencyID="{cur}">{fmt(t["tax_exclusive"])}</cbc:TaxExclusiveAmount>'
		f'<cbc:TaxInclusiveAmount currencyID="{cur}">{fmt(t["tax_inclusive"])}</cbc:TaxInclusiveAmount>'
		f'<cbc:AllowanceTotalAmount currencyID="{cur}">{fmt(t["allowance"])}</cbc:AllowanceTotalAmount>'
		+ (f'<cbc:ChargeTotalAmount currencyID="{cur}">{fmt(t["charge"])}</cbc:ChargeTotalAmount>' if t["charge"] else "")
		+ f'<cbc:PrepaidAmount currencyID="{cur}">{fmt(t["prepaid"])}</cbc:PrepaidAmount>'
		+ (f'<cbc:PayableRoundingAmount currencyID="{cur}">{fmt(t["rounding"])}</cbc:PayableRoundingAmount>' if t["rounding"] else "")
		+ f'<cbc:PayableAmount currencyID="{cur}">{fmt(t["payable"])}</cbc:PayableAmount>'
		"</cac:LegalMonetaryTotal>"
	)

	n = 0
	for ln in t["lines"]:
		n += 1
		qty = D(ln.get("qty") or 1)
		price = D(ln.get("unit_price")) if ln.get("unit_price") is not None else (ln["line_ext"] / qty if qty else 0)
		pct_el = "" if ln["tax_category"] == "O" else f"<cbc:Percent>{fmt(ln['tax_percent'])}</cbc:Percent>"
		price_xml = f'<cac:Price><cbc:PriceAmount currencyID="{cur}">{_num6(price)}</cbc:PriceAmount>'
		gross = D(ln.get("gross_price") or 0)
		if gross > price:  # item price discount (BT-147 / BT-148): net price = gross - discount
			disc = gross - D(_num6(price))
			price_xml += (
				"<cac:AllowanceCharge><cbc:ChargeIndicator>false</cbc:ChargeIndicator><cbc:AllowanceChargeReason>discount</cbc:AllowanceChargeReason>"
				f'<cbc:Amount currencyID="{cur}">{_num6(disc)}</cbc:Amount><cbc:BaseAmount currencyID="{cur}">{_num6(gross)}</cbc:BaseAmount></cac:AllowanceCharge>'
			)
		x.append(
			"<cac:InvoiceLine>"
			f"<cbc:ID>{e(ln.get('id') or n)}</cbc:ID>"
			f'<cbc:InvoicedQuantity unitCode="{e(ln.get("uom_code") or "PCE")}">{qty.normalize():f}</cbc:InvoicedQuantity>'
			f'<cbc:LineExtensionAmount currencyID="{cur}">{fmt(ln["line_ext"])}</cbc:LineExtensionAmount>'
			f'<cac:TaxTotal><cbc:TaxAmount currencyID="{cur}">{fmt(ln["tax_amount"])}</cbc:TaxAmount>'
			f'<cbc:RoundingAmount currencyID="{cur}">{fmt(ln["line_ext"] + ln["tax_amount"])}</cbc:RoundingAmount></cac:TaxTotal>'
			f"<cac:Item>{_el('cbc:Name', ln.get('name') or 'Item')}"
			f"<cac:ClassifiedTaxCategory><cbc:ID>{ln['tax_category']}</cbc:ID>{pct_el}"
			"<cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:ClassifiedTaxCategory></cac:Item>"
			+ price_xml + "</cac:Price></cac:InvoiceLine>"
		)
	for p in t["prepayments"]:  # advance adjustment lines (KSA-26..KSA-34)
		n += 1
		pct_el = "" if p["category"] == "O" else f"<cbc:Percent>{fmt(p['percent'])}</cbc:Percent>"
		x.append(
			"<cac:InvoiceLine>"
			f"<cbc:ID>{n}</cbc:ID>"
			'<cbc:InvoicedQuantity unitCode="PCE">0.000000</cbc:InvoicedQuantity>'
			f'<cbc:LineExtensionAmount currencyID="{cur}">0.00</cbc:LineExtensionAmount>'
			"<cac:DocumentReference>" + _el("cbc:ID", p["id"]) + _el("cbc:UUID", p.get("uuid")) + _el("cbc:IssueDate", p.get("issue_date"))
			+ _el("cbc:IssueTime", p.get("issue_time")) + "<cbc:DocumentTypeCode>386</cbc:DocumentTypeCode></cac:DocumentReference>"
			f'<cac:TaxTotal><cbc:TaxAmount currencyID="{cur}">0.00</cbc:TaxAmount><cbc:RoundingAmount currencyID="{cur}">0.00</cbc:RoundingAmount>'
			"<cac:TaxSubtotal>"
			f'<cbc:TaxableAmount currencyID="{cur}">{fmt(p["taxable"])}</cbc:TaxableAmount>'
			f'<cbc:TaxAmount currencyID="{cur}">{fmt(p["tax"])}</cbc:TaxAmount>'
			+ _tax_category(p["category"], p["percent"], p.get("exemption_code"), p.get("exemption_reason"))
			+ "</cac:TaxSubtotal></cac:TaxTotal>"
			f"<cac:Item>{_el('cbc:Name', p.get('name') or 'Prepayment adjustment')}"
			f"<cac:ClassifiedTaxCategory><cbc:ID>{p['category']}</cbc:ID>{pct_el}"
			"<cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:ClassifiedTaxCategory></cac:Item>"
			f'<cac:Price><cbc:PriceAmount currencyID="{cur}">0.00</cbc:PriceAmount></cac:Price>'
			"</cac:InvoiceLine>"
		)
	x.append("</Invoice>")
	return "".join(x[:1]) + "\n" + "".join(x[1:]), t
