"""ZATCA (Fatoora) constants. Pure Python - no Frappe imports."""

import base64
import hashlib

ENVIRONMENTS = {
	"Sandbox": "https://gw-fatoora.zatca.gov.sa/e-invoicing/developer-portal",
	"Simulation": "https://gw-fatoora.zatca.gov.sa/e-invoicing/simulation",
	"Production": "https://gw-fatoora.zatca.gov.sa/e-invoicing/core",
}

# Certificate template name placed in the CSR (OID 1.3.6.1.4.1.311.20.2)
CERT_TEMPLATE = {
	"Sandbox": "TSTZATCA-Code-Signing",
	"Simulation": "PREZATCA-Code-Signing",
	"Production": "ZATCA-Code-Signing",
}

# The developer portal (sandbox) always accepts this OTP
SANDBOX_OTP = "123345"

# PIH of the very first invoice of an EGS unit = base64(sha256 hex of "0")
INITIAL_PIH = base64.b64encode(hashlib.sha256(b"0").hexdigest().encode()).decode()

INVOICE_TYPE_CODES = {"invoice": "388", "debit": "383", "credit": "381", "prepayment": "386"}

# InvoiceTypeCode/@name : position 1-2 = 01 standard / 02 simplified, then
# 3rd-party, nominal, export, summary, self-billed flags
TRANSACTION_NAME = {"standard": "0100000", "simplified": "0200000"}

PAYMENT_MEANS = {
	"Cash": "10",
	"Credit": "30",
	"Bank Transfer": "42",
	"Bank Card": "48",
	"Not Defined": "1",
}

# VAT exemption / zero-rating reasons (ZATCA code list)
VATEX = {
	"VATEX-SA-29": ("E", "Financial services mentioned in Article 29 of the VAT Regulations"),
	"VATEX-SA-29-7": ("E", "Life insurance services mentioned in Article 29 of the VAT Regulations"),
	"VATEX-SA-30": ("E", "Real estate transactions mentioned in Article 30 of the VAT Regulations"),
	"VATEX-SA-32": ("Z", "Export of goods"),
	"VATEX-SA-33": ("Z", "Export of services"),
	"VATEX-SA-34-1": ("Z", "The international transport of Goods"),
	"VATEX-SA-34-2": ("Z", "International transport of passengers"),
	"VATEX-SA-34-3": ("Z", "Services directly connected and incidental to a Supply of international passenger transport"),
	"VATEX-SA-34-4": ("Z", "Supply of a qualifying means of transport"),
	"VATEX-SA-34-5": ("Z", "Any services relating to Goods or passenger transportation, as defined in article twenty five of these Regulations"),
	"VATEX-SA-35": ("Z", "Medicines and medical equipment"),
	"VATEX-SA-36": ("Z", "Qualifying metals"),
	"VATEX-SA-EDU": ("Z", "Private education to citizen"),
	"VATEX-SA-HEA": ("Z", "Private healthcare to citizen"),
	"VATEX-SA-MLTRY": ("Z", "Supply of qualified military goods"),
	"VATEX-SA-OOS": ("O", "Reason is free text, to be provided by the taxpayer on case to case basis."),
}

NS = {
	"inv": "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2",
	"cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
	"cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
	"ext": "urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2",
	"sig": "urn:oasis:names:specification:ubl:schema:xsd:CommonSignatureComponents-2",
	"sac": "urn:oasis:names:specification:ubl:schema:xsd:SignatureAggregateComponents-2",
	"sbc": "urn:oasis:names:specification:ubl:schema:xsd:SignatureBasicComponents-2",
	"ds": "http://www.w3.org/2000/09/xmldsig#",
	"xades": "http://uri.etsi.org/01903/v1.3.2#",
}

# UNTDID 5189 allowance reasons (document discount)
DISCOUNT_REASONS = {
	"95": "Discount", "41": "Bonus for works ahead of schedule", "42": "Other bonus", "60": "Manufacturer's consumer discount",
	"62": "Due to military status", "63": "Due to work accident", "64": "Special agreement", "65": "Production error discount",
	"66": "New outlet discount", "67": "Sample discount", "68": "End-of-range discount", "70": "Incoterm discount",
	"71": "Point of sales threshold allowance", "88": "Material surcharge/deduction", "100": "Special rebate",
	"102": "Fixed long term", "103": "Temporary", "104": "Standard", "105": "Yearly turnover",
}

# UNTDID 7161 charge reasons
CHARGE_REASONS = {
	"FC": "Freight service", "AA": "Advertising", "ABL": "Additional packaging", "ADR": "Other services", "CG": "Cleaning",
	"DL": "Delivery", "IN": "Insurance", "PC": "Packing", "SH": "Special handling", "TAC": "Testing",
}
