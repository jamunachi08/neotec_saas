"""Local validation of a ZATCA invoice XML against the key business rules (pure Python, lxml).

Runs before the invoice is sent so data problems show on the invoice instead of a ZATCA rejection.
Covers the rules that the generated XML can break through ERPNext data: transaction code and flag
combinations, references, dates, parties, IDs, VAT categories and exemption reasons, every total
(BR-CO-*), per-category tax (BR-S/Z/E/O-08/09), line rounding (BR-KSA-51), prepayment adjustment
(BR-KSA-80 and related) and decimals. ZATCA remains the final authority.

Codes: ZATCA / EN 16931 rule numbers where the check maps to one rule; NF-* for our own checks.

validate(xml, today=None) -> [{"level": "error"|"warning", "code": str, "message": str}]
"""

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from lxml import etree

NS = {
	"inv": "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2",
	"cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
	"cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
}
VAT_RE = re.compile(r"^3[0-9]{13}3$", re.ASCII)

# Fixed formats of Saudi identifiers; other schemes must be letters and digits only
ID_FORMATS = {
	"NAT": (r"1[0-9]{9}", "national ID must be exactly 10 digits starting with 1"),
	"IQA": (r"2[0-9]{9}", "Iqama must be exactly 10 digits starting with 2"),
	"CRN": (r"[0-9]{10}", "commercial registration must be exactly 10 digits"),
	"700": (r"7[0-9]{9}", "700 number must be exactly 10 digits starting with 7"),
	"TIN": (r"[0-9]{10}", "tax identification number (TIN) must be exactly 10 digits"),
}


def party_id_problem(scheme: str, value: str):
	"""Why a party ID does not fit its scheme, or None (pure)."""
	v = value or ""
	fmt = ID_FORMATS.get((scheme or "").upper())
	if fmt:
		return None if re.fullmatch(fmt[0], v) else fmt[1]
	return None if re.fullmatch(r"[A-Za-z0-9]+", v) else "letters and digits only, no spaces or symbols"
EXEMPT_CODES = {
	"E": {"VATEX-SA-29", "VATEX-SA-29-7", "VATEX-SA-30"},
	"Z": {"VATEX-SA-32", "VATEX-SA-33", "VATEX-SA-34-1", "VATEX-SA-34-2", "VATEX-SA-34-3", "VATEX-SA-34-4",
		"VATEX-SA-34-5", "VATEX-SA-35", "VATEX-SA-36", "VATEX-SA-EDU", "VATEX-SA-HEA", "VATEX-SA-MLTRY"},
	"O": {"VATEX-SA-OOS"},
}
TOL = Decimal("0.01")


def _d(v) -> Decimal:
	try:
		return Decimal((v or "0").strip())
	except (InvalidOperation, AttributeError):
		return Decimal("NaN")


def _decimals(v: str) -> int:
	v = (v or "").strip()
	return len(v.split(".")[1]) if "." in v else 0


def validate(xml, today: date | None = None) -> list:
	root = etree.fromstring(xml.encode() if isinstance(xml, str) else xml)
	out = []

	def err(code, msg):
		out.append({"level": "error", "code": code, "message": msg})

	def warn(code, msg):
		out.append({"level": "warning", "code": code, "message": msg})

	def t(path, node=root):
		r = node.find(path, NS)
		return (r.text or "").strip() if r is not None and r.text else ""

	def all_(path, node=root):
		return node.findall(path, NS)

	# ---- type and transaction code
	tc = root.find("cbc:InvoiceTypeCode", NS)
	type_code = (tc.text or "").strip() if tc is not None else ""
	name = tc.get("name", "") if tc is not None else ""
	if type_code not in ("388", "381", "383", "386"):
		err("BR-KSA-05", f"Invoice type code {type_code or '(missing)'} must be 388, 381, 383 or 386")
	if not re.fullmatch(r"0[12][01]{5}", name):
		err("BR-KSA-06", f"Transaction code '{name}' must be 01 or 02 followed by five 0/1 flags")
		return out
	simplified = name[:2] == "02"
	third, nominal, export, summary, selfb = (name[i] == "1" for i in range(2, 7))
	if simplified and (export or selfb):
		err("BR-KSA-31", "A simplified invoice cannot be an export or a self-billed invoice")
	if export and selfb:
		err("NF-EXPORT-SELF", "An export invoice cannot be self-billed")

	# ---- dates
	issue = t("cbc:IssueDate")
	try:
		issue_d = date.fromisoformat(issue)
		if issue_d > (today or date.today()):
			err("BR-KSA-04", f"Issue date {issue} is in the future")
	except ValueError:
		err("BR-KSA-04", f"Issue date '{issue}' is not a valid date")
		issue_d = None
	if not re.fullmatch(r"[0-9]{2}:[0-9]{2}:[0-9]{2}", t("cbc:IssueTime")):
		err("BR-KSA-70", "Issue time must be HH:MM:SS")
	supply, supply_end = t("cac:Delivery/cbc:ActualDeliveryDate"), t("cac:Delivery/cbc:LatestDeliveryDate")
	if not simplified and type_code == "388" and not supply:
		err("BR-KSA-15", "A standard tax invoice needs a supply date")
	if summary and not (supply and supply_end):
		err("NF-SUMMARY-DATES", "A summary invoice needs a supply date and a supply end date")
	if supply_end and not supply:
		err("BR-KSA-35", "A supply end date needs a supply date")
	if supply and supply_end and supply_end < supply:
		err("BR-KSA-36", "The supply end date must be on or after the supply date")

	# ---- currency
	if t("cbc:TaxCurrencyCode") != "SAR":
		err("BR-KSA-68", "Tax currency code must be SAR")
	cur = t("cbc:DocumentCurrencyCode")
	sar_total = [x for x in all_("cac:TaxTotal") if x.find("cac:TaxSubtotal", NS) is None]
	if not sar_total or (sar_total[0].find("cbc:TaxAmount", NS).get("currencyID") != "SAR"):
		err("NF-SAR-TOTAL", "The second tax total in SAR is missing")

	# ---- references
	if type_code in ("381", "383"):
		refs = [t("cac:InvoiceDocumentReference/cbc:ID", b) for b in all_("cac:BillingReference")]
		if not refs or any(r in ("", "N/A") for r in refs):
			err("BR-KSA-56", "A credit or debit note must reference the original invoice")
		if not t("cac:PaymentMeans/cbc:InstructionNote"):
			err("BR-KSA-17", "A credit or debit note needs the reason (instruction note)")
	if not t("cac:AdditionalDocumentReference[cbc:ID='ICV']/cbc:UUID"):
		err("BR-KSA-33", "Invoice counter (ICV) is missing")
	if not t("cac:AdditionalDocumentReference[cbc:ID='PIH']/cac:Attachment/cbc:EmbeddedDocumentBinaryObject"):
		err("NF-PIH", "Previous invoice hash (PIH) is missing")

	# ---- parties
	seller_vat = t("cac:AccountingSupplierParty/cac:Party/cac:PartyTaxScheme/cbc:CompanyID")
	if not VAT_RE.match(seller_vat):
		err("BR-KSA-39", "Seller VAT number must be 15 digits starting and ending with 3")
	sp = "cac:AccountingSupplierParty/cac:Party/cac:PostalAddress/"
	for tag, code in (("cbc:StreetName", "BR-KSA-09"), ("cbc:BuildingNumber", "BR-KSA-09"), ("cbc:PostalZone", "BR-KSA-09"),
			("cbc:CityName", "BR-KSA-09"), ("cbc:CitySubdivisionName", "BR-KSA-09")):
		if not t(sp + tag):
			err(code, f"Seller address is missing {tag.split(':')[1]}")
	if t(sp + "cbc:BuildingNumber") and not re.fullmatch(r"[0-9]{4}", t(sp + "cbc:BuildingNumber")):
		err("BR-KSA-37", "Seller building number must be 4 digits")
	if t(sp + "cbc:PostalZone") and not re.fullmatch(r"[0-9]{5}", t(sp + "cbc:PostalZone")):
		err("NF-POSTAL", "Seller postal code must be 5 digits")
	if not re.fullmatch(r"[0-9]{4}", t(sp + "cbc:PlotIdentification") or ""):
		err("NF-ADDITIONAL", "Seller additional number must be exactly 4 digits")
	sid = t("cac:AccountingSupplierParty/cac:Party/cac:PartyIdentification/cbc:ID")
	sid_scheme = (root.xpath("cac:AccountingSupplierParty/cac:Party/cac:PartyIdentification/cbc:ID/@schemeID", namespaces=NS) or [""])[0]
	if not sid:
		err("BR-KSA-08", "Seller ID (commercial registration or other ID) is missing")
	elif party_id_problem(sid_scheme, sid):
		err("BR-KSA-08", "Seller ID: " + party_id_problem(sid_scheme, sid))
	if not t("cac:AccountingSupplierParty/cac:Party/cac:PartyLegalEntity/cbc:RegistrationName"):
		err("BR-06", "Seller name is missing")

	bp = "cac:AccountingCustomerParty/cac:Party/"
	buyer_vat = t(bp + "cac:PartyTaxScheme/cbc:CompanyID")
	buyer_country = t(bp + "cac:PostalAddress/cac:Country/cbc:IdentificationCode") or ""
	buyer_id = t(bp + "cac:PartyIdentification/cbc:ID")
	bid_scheme = (root.xpath(bp + "cac:PartyIdentification/cbc:ID/@schemeID", namespaces=NS) or [""])[0]
	if buyer_id and party_id_problem(bid_scheme, buyer_id):
		err("BR-KSA-14", "Buyer ID: " + party_id_problem(bid_scheme, buyer_id))
	if buyer_vat and buyer_country in ("", "SA") and not VAT_RE.match(buyer_vat):
		err("BR-KSA-44", "Buyer VAT number must be 15 digits starting and ending with 3")
	if not simplified:
		if not t(bp + "cac:PartyLegalEntity/cbc:RegistrationName"):
			err("NF-BUYER-NAME", "A standard invoice needs the buyer name")
		if not export and not buyer_vat and not buyer_id:
			err("NF-BUYER-ID", "A standard invoice needs the buyer VAT number or another buyer ID")
		if buyer_country == "SA":
			for tag in ("cbc:StreetName", "cbc:BuildingNumber", "cbc:PostalZone", "cbc:CityName", "cbc:CitySubdivisionName"):
				if not t(bp + "cac:PostalAddress/" + tag):
					err("NF-BUYER-ADDRESS", f"Buyer address in Saudi Arabia is missing {tag.split(':')[1]}")
			bno = t(bp + "cac:PostalAddress/cbc:BuildingNumber")
			if bno and not re.fullmatch(r"[0-9]{4}", bno):
				err("BR-KSA-37", "Buyer building number must be exactly 4 digits")
			pz = t(bp + "cac:PostalAddress/cbc:PostalZone")
			if pz and not re.fullmatch(r"[0-9]{5}", pz):
				err("BR-KSA-67", "Buyer postal code must be exactly 5 digits")
			if not re.fullmatch(r"[0-9]{4}", t(bp + "cac:PostalAddress/cbc:PlotIdentification") or ""):
				err("NF-ADDITIONAL", "Buyer additional number must be exactly 4 digits")
		elif not buyer_country:
			err("BR-KSA-10", "Buyer country is missing")
	elif buyer_country == "SA":
		# simplified: no address is needed, but any address that is sent must be exact
		pa = bp + "cac:PostalAddress/"
		for tag, n, code, label in (("cbc:BuildingNumber", 4, "BR-KSA-37", "building number"), ("cbc:PlotIdentification", 4, "NF-ADDITIONAL", "additional number"),
				("cbc:PostalZone", 5, "BR-KSA-67", "postal code")):
			v = t(pa + tag)
			if v and not re.fullmatch(f"[0-9]{{{n}}}", v):
				err(code, f"Buyer {label} must be exactly {n} digits")
		if export and buyer_country == "SA":
			warn("NF-EXPORT-SA", "Export invoice with a buyer address in Saudi Arabia")
	if simplified and summary and not t(bp + "cac:PartyLegalEntity/cbc:RegistrationName"):
		err("NF-SUMMARY-BUYER", "A simplified summary invoice needs the buyer name")

	# ---- QR for simplified
	if simplified and not t("cac:AdditionalDocumentReference[cbc:ID='QR']/cac:Attachment/cbc:EmbeddedDocumentBinaryObject"):
		err("NF-QR", "A simplified invoice needs the QR code")

	# ---- lines and categories
	groups = {}
	line_sum = Decimal("0")
	prepay_taxable, prepay_tax, has_prepay = Decimal("0"), Decimal("0"), False
	for ln in all_("cac:InvoiceLine"):
		lid = t("cbc:ID", ln)
		ref = ln.find("cac:DocumentReference", NS)
		if ref is not None and t("cbc:DocumentTypeCode", ref) == "386":
			has_prepay = True
			for tag, code in (("cbc:ID", "KSA-26"), ("cbc:IssueDate", "KSA-28"), ("cbc:IssueTime", "KSA-29")):
				if not t(tag, ref):
					err("NF-PREPAY-REF", f"Prepayment line {lid}: {code} {tag.split(':')[1]} of the prepayment invoice is missing")
			sub = ln.find("cac:TaxTotal/cac:TaxSubtotal", NS)
			if sub is None:
				err("BR-KSA-75", f"Prepayment line {lid}: prepayment taxable and VAT amounts are missing")
				continue
			ptx, pvat = _d(t("cbc:TaxableAmount", sub)), _d(t("cbc:TaxAmount", sub))
			pcat, prate = t("cac:TaxCategory/cbc:ID", sub), _d(t("cac:TaxCategory/cbc:Percent", sub))
			if abs(pvat - (ptx * prate / 100).quantize(TOL)) > TOL:
				err("NF-PREPAY-VAT", f"Prepayment line {lid}: VAT {pvat} must be {ptx} x {prate}%")
			if pcat in ("Z", "E", "O"):
				code = t("cac:TaxCategory/cbc:TaxExemptionReasonCode", sub)
				if code not in EXEMPT_CODES[pcat]:
					err("NF-EXEMPT-CODE", f"Prepayment line {lid}: exemption reason {code or '(missing)'} does not fit category {pcat}")
			if _d(t("cbc:LineExtensionAmount", ln)) != 0:
				err("NF-PREPAY-LINE", f"Prepayment line {lid}: line amount must be 0")
			prepay_taxable += ptx
			prepay_tax += pvat
			continue
		ext = _d(t("cbc:LineExtensionAmount", ln))
		lvat = _d(t("cac:TaxTotal/cbc:TaxAmount", ln))
		rnd = _d(t("cac:TaxTotal/cbc:RoundingAmount", ln))
		cat = t("cac:Item/cac:ClassifiedTaxCategory/cbc:ID", ln)
		rate = _d(t("cac:Item/cac:ClassifiedTaxCategory/cbc:Percent", ln))
		line_sum += ext
		if _decimals(t("cbc:LineExtensionAmount", ln)) > 2:
			err("BR-DEC-23", f"Line {lid}: amount has more than 2 decimals")
		if cat not in ("S", "Z", "E", "O"):
			err("NF-CATEGORY", f"Line {lid}: VAT category {cat or '(missing)'} is not S, Z, E or O")
		if cat == "S" and rate <= 0:
			err("BR-S-05", f"Line {lid}: standard-rated line needs a VAT rate above 0")
		if cat in ("Z", "E", "O") and rate != 0:
			err(f"BR-{cat}-05", f"Line {lid}: category {cat} must have 0% VAT")
		if abs(lvat - (ext * (rate if cat == "S" else 0) / 100).quantize(TOL)) > TOL:
			err("BR-KSA-50", f"Line {lid}: VAT {lvat} does not match {ext} x {rate}%")
		if abs(rnd - (ext + lvat)) > TOL:
			err("BR-KSA-51", f"Line {lid}: amount with VAT {rnd} must equal {ext} + {lvat}")
		price = ln.find("cac:Price", NS)
		pa = price.find("cac:AllowanceCharge", NS) if price is not None else None
		if pa is not None:
			net, disc, base = _d(t("cbc:PriceAmount", price)), _d(t("cbc:Amount", pa)), _d(t("cbc:BaseAmount", pa))
			if base and abs(net - (base - disc)) > Decimal("0.000001"):
				err("NF-PRICE", f"Line {lid}: net price {net} must equal gross {base} minus discount {disc}")
		groups.setdefault((cat, rate if cat == "S" else Decimal("0")), Decimal("0"))
		groups[(cat, rate if cat == "S" else Decimal("0"))] += ext

	allow_sum = charge_sum = Decimal("0")
	for ac in all_("cac:AllowanceCharge"):
		is_charge = t("cbc:ChargeIndicator", ac) == "true"
		amt = _d(t("cbc:Amount", ac))
		cat = t("cac:TaxCategory/cbc:ID", ac)
		rate = _d(t("cac:TaxCategory/cbc:Percent", ac))
		if not cat:
			err("BR-32" if not is_charge else "BR-37", "Document allowance or charge without a VAT category")
		if not (t("cbc:AllowanceChargeReason", ac) or t("cbc:AllowanceChargeReasonCode", ac)):
			err("BR-33" if not is_charge else "BR-38", "Document allowance or charge without a reason")
		key = (cat, rate if cat == "S" else Decimal("0"))
		groups.setdefault(key, Decimal("0"))
		groups[key] += amt if is_charge else -amt
		if is_charge:
			charge_sum += amt
		else:
			allow_sum += amt

	# ---- document tax total per category
	tax_total = Decimal("0")
	main = [x for x in all_("cac:TaxTotal") if x.find("cac:TaxSubtotal", NS) is not None]
	seen = set()
	if main:
		for sub in main[0].findall("cac:TaxSubtotal", NS):
			cat = t("cac:TaxCategory/cbc:ID", sub)
			rate = _d(t("cac:TaxCategory/cbc:Percent", sub))
			taxable, vat = _d(t("cbc:TaxableAmount", sub)), _d(t("cbc:TaxAmount", sub))
			key = (cat, rate if cat == "S" else Decimal("0"))
			seen.add(key)
			if key in groups and abs(taxable - groups[key]) > TOL:
				err(f"BR-{cat}-08", f"Category {cat} {rate}%: taxable {taxable} must equal lines + charges - allowances = {groups[key]}")
			if abs(vat - (taxable * (rate if cat == 'S' else 0) / 100).quantize(TOL)) > TOL:
				err(f"BR-{cat}-09", f"Category {cat} {rate}%: VAT {vat} must be {taxable} x {rate}%")
			if cat in ("Z", "E", "O"):
				code = t("cac:TaxCategory/cbc:TaxExemptionReasonCode", sub)
				if code not in EXEMPT_CODES[cat]:
					err("NF-EXEMPT-CODE", f"Category {cat}: exemption reason {code or '(missing)'} is not valid for this category")
				if not t("cac:TaxCategory/cbc:TaxExemptionReason", sub):
					err("NF-EXEMPT-TEXT", f"Category {cat}: exemption reason text is missing")
			tax_total += vat
		if abs(_d(t("cbc:TaxAmount", main[0])) - tax_total) > TOL:
			err("BR-CO-14", "Invoice VAT total must equal the sum of category VAT amounts")
	missing = [k for k in groups if k not in seen]
	if missing:
		err("BR-CO-18", f"No VAT breakdown for categories {', '.join(f'{c} {r}%' for c, r in missing)}")

	# ---- monetary totals
	m = "cac:LegalMonetaryTotal/"
	lea, tea, tia = _d(t(m + "cbc:LineExtensionAmount")), _d(t(m + "cbc:TaxExclusiveAmount")), _d(t(m + "cbc:TaxInclusiveAmount"))
	ata, cta = _d(t(m + "cbc:AllowanceTotalAmount")), _d(t(m + "cbc:ChargeTotalAmount"))
	pre, rnd, pay = _d(t(m + "cbc:PrepaidAmount")), _d(t(m + "cbc:PayableRoundingAmount")), _d(t(m + "cbc:PayableAmount"))
	if abs(lea - line_sum) > TOL:
		err("BR-CO-10", f"Line total {lea} must equal the sum of line amounts {line_sum}")
	if abs(ata - allow_sum) > TOL:
		err("BR-CO-11", f"Allowance total {ata} must equal the sum of document allowances {allow_sum}")
	if abs(cta - charge_sum) > TOL:
		err("BR-CO-12", f"Charge total {cta} must equal the sum of document charges {charge_sum}")
	if abs(tea - (lea - ata + cta)) > TOL:
		err("BR-CO-13", f"Total without VAT {tea} must equal {lea} - {ata} + {cta}")
	if abs(tia - (tea + tax_total)) > TOL:
		err("BR-CO-15", f"Total with VAT {tia} must equal {tea} + {tax_total}")
	if abs(pay - (tia - pre + rnd)) > TOL:
		err("BR-CO-16", f"Amount due {pay} must equal {tia} - {pre} + {rnd}")
	if has_prepay and abs(pre - (prepay_taxable + prepay_tax)) > TOL:
		err("BR-KSA-80", f"Prepaid amount {pre} must equal prepayment taxable {prepay_taxable} + VAT {prepay_tax}")
	if not has_prepay and pre > 0:
		warn("BR-KSA-80", "Prepaid amount without prepayment adjustment lines")
	if type_code == "386" and has_prepay:
		err("NF-PREPAY-386", "A prepayment invoice cannot itself deduct a prepayment")
	for label, v in (("TaxInclusiveAmount", t(m + "cbc:TaxInclusiveAmount")), ("PayableAmount", t(m + "cbc:PayableAmount"))):
		if _decimals(v) > 2:
			err("BR-DEC-14", f"{label} has more than 2 decimals")
	if cur and cur != "SAR" and not sar_total:
		err("NF-SAR-TOTAL", "Foreign-currency invoice needs the VAT total in SAR")
	return out
