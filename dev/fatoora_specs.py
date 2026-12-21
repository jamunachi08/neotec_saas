"""Single source of truth for all Neotec SaaS Hub DocTypes.

Run `python dev/gen_doctypes.py` to (re)generate DocType JSON. Controllers are
hand-written and never overwritten.
"""


def F(fieldname, fieldtype="Data", label=None, options=None, **kw):
	d = {"fieldname": fieldname, "fieldtype": fieldtype}
	if fieldtype not in ("Section Break", "Column Break", "Tab Break") or label:
		d["label"] = label or fieldname.replace("_", " ").title()
	if options is not None:
		d["options"] = options
	d.update(kw)
	return d


def S(label=None, collapsible=0, **kw):
	return F("__sb", "Section Break", label, collapsible=collapsible, **kw)


def C():
	return F("__cb", "Column Break")


RO = {"read_only": 1}
SM = {"role": "System Manager"}


def perms(*roles, write=True, create=True, delete=True, submit=False, read_only=()):
	out = []
	for r in roles:
		p = {"role": r, "read": 1, "write": int(write), "create": int(create), "delete": int(delete),
			"report": 1, "export": 1, "print": 1, "email": 1, "share": 1}
		if submit:
			p.update(submit=1, cancel=1, amend=1)
		out.append(p)
	for r in read_only:
		out.append({"role": r, "read": 1, "report": 1, "print": 1})
	return out


SINGLE_PERM = [{"role": "System Manager", "read": 1, "write": 1, "create": 1, "print": 1, "email": 1, "share": 1}]

VATEX_OPTIONS = "\n" + "\n".join(["VATEX-SA-29", "VATEX-SA-29-7", "VATEX-SA-30", "VATEX-SA-32", "VATEX-SA-33", "VATEX-SA-34-1",
	"VATEX-SA-34-2", "VATEX-SA-34-3", "VATEX-SA-34-4", "VATEX-SA-34-5", "VATEX-SA-35", "VATEX-SA-36", "VATEX-SA-EDU", "VATEX-SA-HEA",
	"VATEX-SA-MLTRY", "VATEX-SA-OOS"])
CHARGE_CODES = "\n".join(["FC", "AA", "ABL", "ADR", "CG", "DL", "IN", "PC", "SH", "TAC"])

SPECS = [
	dict(
		name="Fatoora Device", module="SaaS Fatoora", autoname="format:EGS-{#####}", title_field="device_name", track_changes=1,
		permissions=perms("System Manager", "Fatoora Manager", read_only=("Accounts Manager", "Accounts User", "Fatoora User")),
		fields=[
			F("device_name", "Data", "Device Name", reqd=1, in_list_view=1),
			F("company", "Link", "Company", "Company", reqd=1, in_list_view=1),
			F("pos_profile", "Link", "POS Profile (optional)", "POS Profile", description="Leave empty to use this device for all invoices of the company"),
			F("branch", "Link", "Branch (optional)", "Branch", description="Invoices of this branch use this device"),
			F("cost_center", "Link", "Cost Center (optional)", "Cost Center", description="Invoices of this cost center use this device"),
			F("users", "Table MultiSelect", "Cashiers (optional)", "Fatoora Device User",
				description="With several devices on one POS profile, list the users whose invoices this device signs"),
			F("is_default", "Check", "Default Device For Company", default="1"),
			C(),
			F("phase", "Select", "Phase", "Phase 2 (Integration)\nPhase 1 (Generation)", default="Phase 2 (Integration)", in_list_view=1),
			F("environment", "Select", "ZATCA Environment", "Sandbox\nSimulation\nProduction", default="Simulation"),
			F("status", "Select", "Status", "Not Onboarded\nCompliance CSID Issued\nCompliance Passed\nActive\nFailed", default="Not Onboarded", read_only=1, in_list_view=1),
			F("certificate_expiry", "Datetime", "Certificate Expires", read_only=1),
			S("Seller (as registered with ZATCA)"),
			F("seller_name", "Data", "Seller Legal Name", reqd=1),
			F("seller_name_ar", "Data", "Seller Legal Name (Arabic)",
				description="Used as the registration name sent to ZATCA when filled; both names print on invoices"),
			F("vat_number", "Data", "VAT Number (15 digits)", reqd=1),
			F("crn", "Data", "Commercial Registration / Other ID", reqd=1),
			F("crn_scheme", "Select", "ID Type", "CRN\nMOM\nMLS\n700\nSAG\nOTH", default="CRN"),
			F("cr_expiry", "Date", "CR Expiry Date", description="A reminder is sent 30 days before"),
			C(),
			F("street", "Data", "Street", reqd=1),
			F("building_no", "Data", "Building No (4 digits)", reqd=1),
			F("additional_no", "Data", "Additional No (4 digits)", reqd=1),
			F("district", "Data", "District", reqd=1),
			F("city", "Data", "City", reqd=1, default="Riyadh"),
			F("postal_code", "Data", "Postal Code (5 digits)", reqd=1),
			S("EGS Unit", collapsible=1),
			F("branch_name", "Data", "Branch / Unit Name", default="Main Branch"),
			F("industry", "Data", "Industry", default="Retail"),
			F("invoice_types", "Select", "Invoice Types", "1100\n1000\n0100", default="1100",
				description="1100 = Standard + Simplified, 1000 = Standard (B2B) only, 0100 = Simplified (B2C) only"),
			C(),
			F("egs_serial", "Data", "EGS Serial", read_only=1),
			F("b2b_rule", "Select", "Treat As Standard (B2B) When", "Customer has VAT number\nCustomer Type is Company", default="Customer has VAT number"),
			F("block_on_clearance_failure", "Check", "Block Submit If Clearance Fails", default="1"),
			F("report_immediately", "Check", "Report Simplified Invoices Immediately", default="1"),
			F("attach_pdf_a3", "Check", "Attach PDF/A-3 With Embedded XML To Standard Invoices", default="1"),
			S("Chain", collapsible=1),
			F("icv", "Int", "Invoice Counter (ICV)", read_only=1),
			F("last_invoice_hash", "Data", "Previous Invoice Hash (PIH)", read_only=1),
			F("onboarded_on", "Datetime", "Onboarded On", read_only=1),
			F("last_success", "Datetime", "Last Accepted Invoice", read_only=1),
			F("last_failure", "Datetime", "Last Failure", read_only=1),
			C(),
			F("compliance_request_id", "Data", "Compliance Request ID", read_only=1),
			S("Credentials", collapsible=1, permlevel=1),
			F("csr", "Long Text", "CSR", read_only=1, permlevel=1),
			F("compliance_token", "Long Text", "Compliance CSID", read_only=1, permlevel=1),
			F("production_token", "Long Text", "Production CSID", read_only=1, permlevel=1),
			F("private_key_enc", "Long Text", "Private Key (encrypted)", hidden=1, read_only=1, permlevel=1),
			F("compliance_secret_enc", "Long Text", "Compliance Secret (encrypted)", hidden=1, read_only=1, permlevel=1),
			F("production_secret_enc", "Long Text", "Production Secret (encrypted)", hidden=1, read_only=1, permlevel=1),
			S("Onboarding Log", collapsible=1),
			F("onboarding_log", "Long Text", "Log", read_only=1, ignore_xss_filter=1),
		],
		extra_perms=[{"role": "System Manager", "permlevel": 1, "read": 1}],
	),
	dict(
		name="Fatoora Invoice", module="SaaS Fatoora", autoname="format:FTI-{YYYY}-{######}", title_field="reference_name",
		search_fields="reference_name,uuid,status",
		permissions=perms("System Manager", "Fatoora Manager", create=False, delete=False, read_only=("Accounts Manager", "Accounts User", "Fatoora User")),
		fields=[
			F("reference_doctype", "Link", "Reference Type", "DocType", read_only=1),
			F("reference_name", "Dynamic Link", "Invoice", "reference_doctype", read_only=1, in_list_view=1),
			F("company", "Link", "Company", "Company", read_only=1, in_standard_filter=1),
			F("device", "Link", "Device", "Fatoora Device", read_only=1, in_standard_filter=1),
			F("environment", "Data", "Environment", read_only=1),
			C(),
			F("status", "Select", "Status", "Pending\nCleared\nCleared with Warnings\nReported\nReported with Warnings\nRejected\nFailed\nPhase 1", in_list_view=1, read_only=1, search_index=1, in_standard_filter=1),
			F("invoice_kind", "Select", "Kind", "Standard\nSimplified", read_only=1, in_list_view=1),
			F("invoice_subtype", "Select", "Type", "Invoice\nCredit Note\nDebit Note\nPrepayment Invoice", read_only=1),
			F("transaction_code", "Data", "Transaction Code (KSA-2)", read_only=1),
			F("prepaid_amount", "Currency", "Prepayment Deducted", read_only=1),
			F("attempts", "Int", "Attempts", read_only=1),
			F("last_attempt", "Datetime", "Last Attempt", read_only=1),
			S("Monitoring"),
			F("posting_date", "Date", "Invoice Date", read_only=1, search_index=1, in_standard_filter=1),
			F("issued_on", "Datetime", "Issued On", read_only=1),
			F("report_deadline", "Datetime", "Must Reach ZATCA By", read_only=1,
				description="Simplified (B2C) invoices must be reported within 24 hours of issue"),
			F("accepted_on", "Datetime", "Accepted On", read_only=1),
			C(),
			F("http_status", "Int", "Last HTTP Status", read_only=1),
			F("response_ms", "Int", "Last Response Time (ms)", read_only=1),
			F("error_count", "Int", "Errors", read_only=1),
			F("warning_count", "Int", "Warnings", read_only=1),
			F("last_message", "Small Text", "First Error / Warning", read_only=1),
			F("sync_note", "Small Text", "Why Not Synced / Last Result", read_only=1, in_list_view=1),
			F("next_attempt", "Datetime", "Next Try", read_only=1),
			F("vat_difference", "Currency", "VAT Difference (ERPNext - ZATCA)", read_only=1),
			F("local_warnings", "Small Text", "Local Validation Warnings", read_only=1),
			S("Chain"),
			F("uuid", "Data", "UUID", read_only=1),
			F("icv", "Int", "ICV", read_only=1),
			F("invoice_hash", "Data", "Invoice Hash", read_only=1),
			C(),
			F("pih", "Data", "Previous Hash", read_only=1),
			F("grand_total", "Currency", "Total With VAT", read_only=1),
			F("vat_total", "Currency", "VAT", read_only=1),
			S("Payload", collapsible=1),
			F("qr_code", "Long Text", "QR (TLV base64)", read_only=1),
			F("signed_xml", "Long Text", "Signed XML", read_only=1, ignore_xss_filter=1),
			F("cleared_xml", "Long Text", "Cleared XML (from ZATCA)", read_only=1, ignore_xss_filter=1),
			F("zatca_messages", "Long Text", "All ZATCA Errors And Warnings", read_only=1, ignore_xss_filter=1),
			F("zatca_response", "Long Text", "ZATCA Response", read_only=1, ignore_xss_filter=1),
		],
	),
	dict(
		name="Fatoora Settings", module="SaaS Fatoora", issingle=1, track_changes=1,
		permissions=perms("System Manager", "Fatoora Manager", create=False, delete=False),
		fields=[
			F("enabled", "Check", "Send Invoices To ZATCA", default="1",
				description="Untick to pause all ZATCA submissions on this site (invoices still get Phase 1 QR codes if a Phase 1 device exists)"),
			F("other_zatca_apps", "Small Text", "Other ZATCA Apps On This Site", read_only=1),
			F("last_retry_run", "Datetime", "Background Sending Last Ran", read_only=1,
				description="Updated every 10 minutes while the site's scheduler runs"),
			S("VAT Accounts"),
			F("vat_accounts", "Table", "VAT Accounts Per Company", "Fatoora VAT Account",
				description="Output VAT: only tax rows on these accounts are sent to ZATCA as VAT (all 'On Net Total' rows when none). Input VAT: used by self-billed invoices and the VAT return."),
			S("Invoices"),
			F("local_validation", "Select", "Check Invoices Before Sending", "Block On Errors\nWarn Only\nOff", default="Block On Errors",
				description="Checks the XML against ZATCA's main business rules before it is signed and sent"),
			F("b2c_mode", "Select", "Simplified (B2C) Invoices", "Send On Submit\nSend In Batches", default="Send On Submit",
				description="Batches go out every 10 minutes, always well inside the 24-hour limit. Standard invoices are always cleared on submit."),
			F("discount_mode", "Select", "Discounts On The E-Invoice", "Net Price\nShow Discounts", default="Net Price",
				description="Show Discounts sends item discounts as price discounts and the invoice discount as a document allowance with a reason"),
			F("buyer_name_language", "Select", "Buyer Name On E-Invoice", "Arabic If Available\nAs Entered", default="Arabic If Available"),
			C(),
			F("prepayment_item", "Link", "Advance Payment Item", "Item",
				description="Item used on advance (386) invoices and, with a negative quantity, to deduct the advance on the final invoice"),
			F("allow_legacy_credit_notes", "Check", "Allow Credit Notes For Invoices Outside ERPNext"),
			F("check_on_save", "Check", "Check ZATCA When A Draft Is Saved", default="1",
				description="After each save of a draft invoice, run the ZATCA check and show the result on the form. Nothing is sent."),
			F("use_fatoora_print_format", "Check", "Make Fatoora Tax Invoice The Default Sales Invoice Print", default="1",
				description="So printed invoices carry this app's ZATCA QR, not one made by another app"),
			F("pos_return_reason", "Data", "Reason Used For POS Returns", default="Goods returned by the customer / إرجاع بضاعة من العميل",
				description="POS returns are made at the till, where there is no reason field; this reason is sent to ZATCA for them"),
			F("allow_pmm", "Check", "Allow Profit Margin Scheme Invoices (not sent to ZATCA)"),
			F("bank_account", "Link", "Bank Account On Printed Invoice", "Bank Account"),
			S("Charge Accounts"),
			F("charge_accounts", "Table", "Charges Sent As Document Charges", "Fatoora Charge Account",
				description="Tax-table rows on these accounts (freight, delivery, installation) are sent to ZATCA as document charges with their VAT category"),
			S("Retention"),
			F("retention_accounts", "Table", "Retention Accounts Per Company", "Fatoora Retention Account",
				description="Retention withheld by customers is moved from the customer's balance to this account when the invoice is submitted"),
			F("post_retention_entry", "Check", "Post A Journal Entry For Retention", default="1"),
			S("Alerts"),
			F("alert_after_hours", "Int", "Alert When Not Accepted After (hours)", default="6"),
			F("notify_on_rejection", "Check", "Alert Immediately On Rejection", default="1"),
			F("certificate_alert_days", "Int", "Warn Before Certificate Expiry (days)", default="30"),
			C(),
			F("alert_recipients", "Small Text", "Extra Alert Emails", description="Comma separated. Users with the Fatoora Manager role always get alerts"),
			F("daily_digest", "Check", "Send Daily Summary Email", default="1"),
			F("digest_recipients", "Small Text", "Extra Daily Summary Emails", description="Comma separated"),
			S("API Log"),
			F("log_api_calls", "Check", "Log Every ZATCA API Call", default="1"),
			F("api_log_retention_days", "Int", "Keep API Log For (days)", default="90"),
			C(),
			F("slow_call_seconds", "Int", "Slow Call Threshold (seconds)", default="10"),
			S("Health"),
			F("health_status", "Select", "Health", "Not Checked\nHealthy\nAttention\nCritical", default="Not Checked", read_only=1),
			F("last_health_check", "Datetime", "Last Health Check", read_only=1),
			C(),
			F("health_summary", "Long Text", "Health Summary", read_only=1, ignore_xss_filter=1),
		],
	),
	dict(name="Fatoora Charge Account", module="SaaS Fatoora", istable=1, permissions=[],
		fields=[
			F("company", "Link", "Company", "Company", reqd=1, in_list_view=1, columns=2),
			F("account", "Link", "Account", "Account", reqd=1, in_list_view=1, columns=3),
			F("reason_code", "Select", "Reason Code", CHARGE_CODES, default="FC", in_list_view=1, columns=2),
			F("reason", "Data", "Reason", in_list_view=1, columns=2),
			F("vat_category", "Select", "VAT Category", "Standard (S)\nZero rated (Z)\nExempt (E)\nOut of scope (O)", default="Standard (S)", in_list_view=1, columns=1),
			F("exemption_code", "Select", "Exemption Reason", VATEX_OPTIONS),
		]),
	dict(name="Fatoora Billing Reference", module="SaaS Fatoora", istable=1, permissions=[],
		fields=[
			F("reference_invoice", "Link", "Original Invoice", "Sales Invoice", in_list_view=1, columns=4),
			F("legacy_invoice_no", "Data", "Or Invoice No. Outside ERPNext", in_list_view=1, columns=4),
			F("legacy_invoice_date", "Date", "Original Invoice Date", in_list_view=1, columns=2),
		]),
	dict(name="Fatoora Prepayment Adjustment", module="SaaS Fatoora", istable=1, permissions=[],
		fields=[
			F("prepayment_invoice", "Link", "Advance (386) Invoice", "Sales Invoice", reqd=1, in_list_view=1, columns=3),
			F("taxable_amount", "Currency", "Amount Deducted (excl. VAT)", options="currency", in_list_view=1, columns=2),
			F("tax_amount", "Currency", "VAT Deducted", options="currency", read_only=1, in_list_view=1, columns=2),
			F("tax_category", "Data", "VAT Category", read_only=1, in_list_view=1, columns=1),
			F("tax_percent", "Float", "VAT %", read_only=1, in_list_view=1, columns=1),
			F("remaining_amount", "Currency", "Remaining Before This Invoice", options="currency", read_only=1, columns=1),
			F("exemption_code", "Data", "Exemption Reason", read_only=1),
			F("prepayment_uuid", "Data", "UUID", read_only=1),
			F("prepayment_date", "Date", "Issue Date", read_only=1),
			F("prepayment_time", "Time", "Issue Time", read_only=1),
		]),
	dict(name="Fatoora VAT Account", module="SaaS Fatoora", istable=1, permissions=[],
		fields=[
			F("company", "Link", "Company", "Company", reqd=1, in_list_view=1),
			F("account", "Link", "VAT Account", "Account", reqd=1, in_list_view=1),
			F("vat_type", "Select", "Type", "Output\nInput", default="Output", in_list_view=1),
		]),
	dict(name="Fatoora Retention Account", module="SaaS Fatoora", istable=1, permissions=[],
		fields=[
			F("company", "Link", "Company", "Company", reqd=1, in_list_view=1),
			F("account", "Link", "Retention Receivable Account", "Account", reqd=1, in_list_view=1),
		]),
	dict(name="Fatoora Device User", module="SaaS Fatoora", istable=1, permissions=[],
		fields=[
			F("user", "Link", "User", "User", reqd=1, in_list_view=1),
		]),
	dict(
		name="Fatoora API Log", module="SaaS Fatoora", autoname="hash", title_field="operation",
		search_fields="reference_name,result",
		permissions=perms("System Manager", "Fatoora Manager", create=False, write=False, read_only=("Accounts Manager", "Fatoora User")),
		fields=[
			F("timestamp", "Datetime", "Time", read_only=1, in_list_view=1, search_index=1),
			F("operation", "Select", "Operation", "Clearance\nReporting\nCompliance CSID\nCompliance Check\nProduction CSID\nCSID Renewal\nOther", read_only=1, in_list_view=1, in_standard_filter=1),
			F("result", "Data", "Result", read_only=1, in_list_view=1, in_standard_filter=1, search_index=1),
			F("http_status", "Int", "HTTP Status", read_only=1, in_list_view=1),
			F("duration_ms", "Int", "Response Time (ms)", read_only=1, in_list_view=1),
			C(),
			F("device", "Link", "Device", "Fatoora Device", read_only=1, in_standard_filter=1),
			F("company", "Link", "Company", "Company", read_only=1, in_standard_filter=1),
			F("environment", "Data", "Environment", read_only=1),
			F("fatoora_invoice", "Link", "ZATCA Record", "Fatoora Invoice", read_only=1),
			F("reference_doctype", "Link", "Reference Type", "DocType", read_only=1),
			F("reference_name", "Dynamic Link", "Invoice", "reference_doctype", read_only=1),
			S("Response"),
			F("error_count", "Int", "Errors", read_only=1),
			F("warning_count", "Int", "Warnings", read_only=1),
			F("messages", "Small Text", "Messages", read_only=1),
			C(),
			F("network_error", "Small Text", "Network Error", read_only=1),
			F("response", "Long Text", "Response Body", read_only=1, ignore_xss_filter=1),
		],
	),
]
