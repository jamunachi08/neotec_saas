"""ZATCA (Fatoora) part of install / migrate: roles, custom fields, Saudi units, settings. Idempotent.

Called from neotec_saas.install on every install and migrate."""

import frappe
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from neotec_saas.saas_fatoora.zatca.constants import DISCOUNT_REASONS, PAYMENT_MEANS

DISCOUNT_OPTIONS = "\n".join(f"{k} - {v}" for k, v in DISCOUNT_REASONS.items())

ROLES = {"Fatoora Manager": 1, "Fatoora User": 1}

VATEX_OPTIONS = "\n" + "\n".join(
	[
		"VATEX-SA-29", "VATEX-SA-29-7", "VATEX-SA-30", "VATEX-SA-32", "VATEX-SA-33", "VATEX-SA-34-1", "VATEX-SA-34-2",
		"VATEX-SA-34-3", "VATEX-SA-34-4", "VATEX-SA-34-5", "VATEX-SA-35", "VATEX-SA-36", "VATEX-SA-EDU", "VATEX-SA-HEA",
		"VATEX-SA-MLTRY", "VATEX-SA-OOS",
	]
)


def after_migrate():
	ensure_roles()
	ensure_fatoora_fields()
	ensure_settings()
	ensure_print_default()
	ensure_customer_rules()
	frappe.db.commit()


OTHER_ZATCA_APPS = ("neotec_zatca", "ksa_vat", "ksa", "zatca_erpgulf", "ksa_compliance", "zatca_integration", "zatca", "erpnext_zatca", "neozatca", "ksa_zatca")


def other_zatca_apps() -> list:
	return [a for a in frappe.get_installed_apps() if a in OTHER_ZATCA_APPS]


BUYER_TYPES = ("VAT Registered Business", "Business Not VAT Registered", "Individual", "Foreign Customer")


def ensure_customer_rules():
	"""Tax ID is required for VAT-registered business customers (standard ERPNext field, so a property setter)."""
	from frappe.custom.doctype.property_setter.property_setter import make_property_setter

	make_property_setter("Customer", "tax_id", "mandatory_depends_on", "eval:doc.fatoora_buyer_type=='VAT Registered Business'", "Code",
		validate_fields_for_doctype=False)
	make_property_setter("Customer", "tax_id", "description",
		"VAT number: exactly 15 digits, starting and ending with 3. Required for ZATCA for VAT registered businesses.", "Small Text",
		validate_fields_for_doctype=False)


def ensure_print_default():
	"""Printed Sales Invoices use Fatoora Tax Invoice, so they carry this app's QR and nothing from other apps."""
	if not frappe.db.exists("Print Format", "Fatoora Tax Invoice"):
		return
	v = frappe.db.get_single_value("Fatoora Settings", "use_fatoora_print_format")
	if v in (None, "") or int(v or 0):
		from frappe.custom.doctype.property_setter.property_setter import make_property_setter

		make_property_setter("Sales Invoice", None, "default_print_format", "Fatoora Tax Invoice", "Data", for_doctype=True, validate_fields_for_doctype=False)


def ensure_roles():
	for role, desk in ROLES.items():
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": desk}).insert(ignore_permissions=True)


def ensure_settings():
	from neotec_saas.saas_fatoora.monitor import other_zatca_apps

	others = ", ".join(other_zatca_apps()) or None
	if frappe.db.get_single_value("Fatoora Settings", "other_zatca_apps") != others:
		frappe.db.set_single_value("Fatoora Settings", "other_zatca_apps", others)
	if not frappe.db.get_single_value("Fatoora Settings", "health_status"):
		s = frappe.get_single("Fatoora Settings")
		s.flags.ignore_mandatory = True
		s.save(ignore_permissions=True)  # stores the field defaults


def _invoice_fields():
	return [
		{"fieldname": "fatoora_section", "fieldtype": "Section Break", "label": "ZATCA E-Invoicing", "collapsible": 1, "insert_after": "remarks"},
		{"fieldname": "fatoora_invoice_type", "fieldtype": "Select", "label": "ZATCA Invoice Type", "options": "Auto\nStandard\nSimplified", "default": "Auto", "insert_after": "fatoora_section", "no_copy": 1},
		{"fieldname": "fatoora_payment_means", "fieldtype": "Select", "label": "ZATCA Payment Means", "options": "\n" + "\n".join(PAYMENT_MEANS.keys()), "insert_after": "fatoora_invoice_type"},
		{"fieldname": "fatoora_exemption_code", "fieldtype": "Select", "label": "VAT Exemption Reason (for 0% lines)", "options": VATEX_OPTIONS, "insert_after": "fatoora_payment_means"},
		{"fieldname": "fatoora_reason", "fieldtype": "Small Text", "label": "Credit / Debit Note Reason", "insert_after": "fatoora_exemption_code", "depends_on": "eval:doc.is_return || doc.is_debit_note",
			"mandatory_depends_on": "eval:(doc.is_return || doc.is_debit_note) && !doc.is_consolidated && doc.doctype != 'POS Invoice'",
			"description": "Required by ZATCA. Say why the original invoice changed, for example 'Goods returned damaged'."},
		{"fieldname": "fatoora_supply_date", "fieldtype": "Date", "label": "Supply Date (if different)", "insert_after": "fatoora_reason",
			"description": "Date the goods were delivered or the service performed. Empty = invoice date"},
		{"fieldname": "fatoora_supply_end_date", "fieldtype": "Date", "label": "Supply End Date", "insert_after": "fatoora_supply_date",
			"description": "For continuous supplies and summary invoices"},
		{"fieldname": "fatoora_contract_reference", "fieldtype": "Data", "label": "Contract Reference", "insert_after": "fatoora_supply_end_date"},
		{"fieldname": "fatoora_discount_reason", "fieldtype": "Select", "label": "Invoice Discount Reason (ZATCA)", "options": DISCOUNT_OPTIONS,
			"default": "95 - Discount", "insert_after": "fatoora_contract_reference", "depends_on": "eval:doc.discount_amount"},
		{"fieldname": "fatoora_cb", "fieldtype": "Column Break", "insert_after": "fatoora_discount_reason"},
		{"fieldname": "fatoora_status", "fieldtype": "Data", "label": "ZATCA Status", "read_only": 1, "no_copy": 1, "allow_on_submit": 1, "insert_after": "fatoora_cb", "in_standard_filter": 1},
		{"fieldname": "fatoora_uuid", "fieldtype": "Data", "label": "ZATCA UUID", "read_only": 1, "no_copy": 1, "allow_on_submit": 1, "insert_after": "fatoora_status"},
		{"fieldname": "fatoora_message", "fieldtype": "Small Text", "label": "ZATCA Message", "read_only": 1, "no_copy": 1, "allow_on_submit": 1, "insert_after": "fatoora_uuid",
			"description": "Why the invoice is not synced yet, or ZATCA's last answer"},
		{"fieldname": "fatoora_invoice", "fieldtype": "Link", "options": "Fatoora Invoice", "label": "ZATCA Record", "read_only": 1, "no_copy": 1, "allow_on_submit": 1, "insert_after": "fatoora_uuid"},
		{"fieldname": "fatoora_qr", "fieldtype": "Long Text", "label": "ZATCA QR", "read_only": 1, "hidden": 1, "no_copy": 1, "allow_on_submit": 1, "insert_after": "fatoora_invoice"},
		{"fieldname": "fatoora_flags_section", "fieldtype": "Section Break", "label": "ZATCA Invoice Kind", "collapsible": 1, "insert_after": "fatoora_qr"},
		{"fieldname": "fatoora_export", "fieldtype": "Check", "label": "Export Invoice", "insert_after": "fatoora_flags_section",
			"description": "Goods or services exported outside the Kingdom (always a standard invoice)"},
		{"fieldname": "fatoora_third_party", "fieldtype": "Check", "label": "Third-party Invoice", "insert_after": "fatoora_export",
			"description": "Issued by a third party on behalf of the seller"},
		{"fieldname": "fatoora_nominal", "fieldtype": "Check", "label": "Nominal Supply", "insert_after": "fatoora_third_party",
			"description": "Supply without consideration (gifts, samples, own use)"},
		{"fieldname": "fatoora_summary", "fieldtype": "Check", "label": "Summary Invoice", "insert_after": "fatoora_nominal",
			"description": "One invoice for several supplies in a period; needs supply date and end date"},
		{"fieldname": "fatoora_flags_cb", "fieldtype": "Column Break", "insert_after": "fatoora_summary"},
		{"fieldname": "fatoora_is_prepayment", "fieldtype": "Check", "label": "Advance Payment Invoice (386)", "insert_after": "fatoora_flags_cb", "no_copy": 1,
			"description": "Tax invoice for an advance received; deduct it later on the final invoice"},
		{"fieldname": "fatoora_pmm", "fieldtype": "Check", "label": "Profit Margin Scheme (not sent to ZATCA)", "insert_after": "fatoora_is_prepayment", "no_copy": 1},
		{"fieldname": "fatoora_refs_section", "fieldtype": "Section Break", "label": "ZATCA References", "collapsible": 1, "insert_after": "fatoora_pmm",
			"collapsible_depends_on": "eval:(doc.fatoora_billing_references || []).length || (doc.fatoora_prepayments || []).length"},
		{"fieldname": "fatoora_billing_references", "fieldtype": "Table", "label": "Original Invoices (credit / debit notes)", "options": "Fatoora Billing Reference",
			"insert_after": "fatoora_refs_section", "depends_on": "eval:doc.is_return || doc.is_debit_note",
			"description": "Add when the note covers more than one invoice, or an invoice issued before ERPNext"},
		{"fieldname": "fatoora_prepayments", "fieldtype": "Table", "label": "Advance Payments Deducted", "options": "Fatoora Prepayment Adjustment",
			"insert_after": "fatoora_billing_references", "depends_on": "eval:!doc.is_return && !doc.fatoora_is_prepayment", "no_copy": 1},
	]


def _purchase_fields():
	"""Purchase Invoice: self-billing (we issue the supplier's tax invoice) and VAT return flags."""
	return [
		{"fieldname": "fatoora_section", "fieldtype": "Section Break", "label": "ZATCA", "collapsible": 1, "insert_after": "remarks",
			"collapsible_depends_on": "eval:doc.fatoora_self_billed || doc.fatoora_customs_import"},
		{"fieldname": "fatoora_self_billed", "fieldtype": "Check", "label": "Self-billed Invoice (we issue it for the supplier)", "insert_after": "fatoora_section",
			"no_copy": 1, "fetch_from": "supplier.fatoora_self_billing", "fetch_if_empty": 1,
			"description": "Signed and cleared with ZATCA by our device, with the supplier as seller. Needs a self-billing agreement with the supplier."},
		{"fieldname": "fatoora_customs_import", "fieldtype": "Check", "label": "Import VAT Paid At Customs", "insert_after": "fatoora_self_billed",
			"fetch_from": "supplier.fatoora_customs_authority", "fetch_if_empty": 1, "description": "VAT return box 8"},
		{"fieldname": "fatoora_exemption_code", "fieldtype": "Select", "label": "VAT Exemption Reason (for 0% lines)", "options": VATEX_OPTIONS,
			"insert_after": "fatoora_customs_import", "depends_on": "eval:doc.fatoora_self_billed"},
		{"fieldname": "fatoora_reason", "fieldtype": "Small Text", "label": "Credit Note Reason", "insert_after": "fatoora_exemption_code",
			"mandatory_depends_on": "eval:doc.fatoora_self_billed && doc.is_return",
			"depends_on": "eval:doc.fatoora_self_billed && doc.is_return"},
		{"fieldname": "fatoora_supply_date", "fieldtype": "Date", "label": "Supply Date (if different)", "insert_after": "fatoora_reason",
			"depends_on": "eval:doc.fatoora_self_billed"},
		{"fieldname": "fatoora_cb", "fieldtype": "Column Break", "insert_after": "fatoora_supply_date"},
		{"fieldname": "fatoora_status", "fieldtype": "Data", "label": "ZATCA Status", "read_only": 1, "no_copy": 1, "allow_on_submit": 1, "insert_after": "fatoora_cb"},
		{"fieldname": "fatoora_uuid", "fieldtype": "Data", "label": "ZATCA UUID", "read_only": 1, "no_copy": 1, "allow_on_submit": 1, "insert_after": "fatoora_status"},
		{"fieldname": "fatoora_message", "fieldtype": "Small Text", "label": "ZATCA Message", "read_only": 1, "no_copy": 1, "allow_on_submit": 1, "insert_after": "fatoora_uuid",
			"description": "Why the invoice is not synced yet, or ZATCA's last answer"},
		{"fieldname": "fatoora_invoice", "fieldtype": "Link", "options": "Fatoora Invoice", "label": "ZATCA Record", "read_only": 1, "no_copy": 1, "allow_on_submit": 1, "insert_after": "fatoora_uuid"},
		{"fieldname": "fatoora_qr", "fieldtype": "Long Text", "label": "ZATCA QR", "read_only": 1, "hidden": 1, "no_copy": 1, "allow_on_submit": 1, "insert_after": "fatoora_invoice"},
	]


def _retention_fields():
	return [
		{"fieldname": "fatoora_retention_section", "fieldtype": "Section Break", "label": "Retention", "collapsible": 1, "insert_after": "fatoora_prepayments",
			"collapsible_depends_on": "eval:doc.fatoora_retention_amount", "depends_on": "eval:!doc.is_return"},
		{"fieldname": "fatoora_retention_percent", "fieldtype": "Percent", "label": "Retention %", "insert_after": "fatoora_retention_section", "no_copy": 0},
		{"fieldname": "fatoora_retention_amount", "fieldtype": "Currency", "label": "Retention Amount", "options": "currency", "insert_after": "fatoora_retention_percent",
			"description": "Withheld by the customer until the end of the defects period. VAT is still charged on the full amount."},
		{"fieldname": "fatoora_retention_cb", "fieldtype": "Column Break", "insert_after": "fatoora_retention_amount"},
		{"fieldname": "fatoora_retention_due_date", "fieldtype": "Date", "label": "Retention Due Date", "insert_after": "fatoora_retention_cb"},
		{"fieldname": "fatoora_amount_due_now", "fieldtype": "Currency", "label": "Amount Due Now", "options": "currency", "read_only": 1, "insert_after": "fatoora_retention_due_date"},
		{"fieldname": "fatoora_retention_entry", "fieldtype": "Link", "options": "Journal Entry", "label": "Retention Journal Entry", "read_only": 1,
			"no_copy": 1, "allow_on_submit": 1, "insert_after": "fatoora_amount_due_now"},
	]


def ensure_fatoora_fields():
	if not frappe.db.exists("DocType", "Sales Invoice"):
		return
	fields = {
		"Sales Invoice": _invoice_fields() + _retention_fields(),
		"Purchase Invoice": _purchase_fields(),
		"Supplier": [
			{"fieldname": "fatoora_supplier_name_ar", "fieldtype": "Data", "label": "Supplier Name (Arabic)", "insert_after": "supplier_name", "translatable": 0},
			{"fieldname": "fatoora_crn", "fieldtype": "Data", "label": "Commercial Registration No. (ZATCA)", "insert_after": "tax_id"},
			{"fieldname": "fatoora_self_billing", "fieldtype": "Check", "label": "Self-billing Agreement (we issue this supplier's invoices)", "insert_after": "fatoora_crn"},
			{"fieldname": "fatoora_customs_authority", "fieldtype": "Check", "label": "Customs Authority (import VAT, VAT return box 8)", "insert_after": "fatoora_self_billing"},
		],
		"Address": [
			{"fieldname": "fatoora_building_no", "fieldtype": "Data", "label": "Building No (ZATCA)", "insert_after": "address_line2", "length": 4,
				"mandatory_depends_on": "eval:doc.country == 'Saudi Arabia'", "description": "4 digits, from the national address"},
			{"fieldname": "fatoora_additional_no", "fieldtype": "Data", "label": "Additional No (ZATCA)", "insert_after": "fatoora_building_no", "length": 4,
				"mandatory_depends_on": "eval:doc.country == 'Saudi Arabia'", "description": "4 digits, from the national address"},
			{"fieldname": "fatoora_district", "fieldtype": "Data", "label": "District (ZATCA)", "insert_after": "fatoora_additional_no",
				"mandatory_depends_on": "eval:doc.country == 'Saudi Arabia'"},
		],
		"Sales Taxes and Charges Template": _template_fields("tax_category"),
		"Item Tax Template": _template_fields("company"),
		"Purchase Taxes and Charges Template": _template_fields("tax_category"),
		"Customer": [
			{"fieldname": "fatoora_customer_name_ar", "fieldtype": "Data", "label": "Customer Name (Arabic)", "insert_after": "customer_name", "translatable": 0},
			{"fieldname": "fatoora_buyer_type", "fieldtype": "Select", "label": "ZATCA Customer Type", "insert_after": "tax_id", "reqd": 1,
				"options": "\n" + "\n".join(BUYER_TYPES),
				"description": "Required for ZATCA. Decides which IDs are required and whether invoices are standard (B2B) or simplified (B2C). Left empty by an import or the till, it is set from the customer type, VAT number and address."},
			{"fieldname": "fatoora_id_scheme", "fieldtype": "Select", "label": "ZATCA Buyer ID Type", "options": "\nCRN\n700\nMOM\nMLS\nSAG\nTIN\nNAT\nIQA\nPAS\nGCC\nOTH",
				"insert_after": "fatoora_buyer_type", "mandatory_depends_on": "eval:doc.fatoora_buyer_type=='Business Not VAT Registered'",
				"description": "CRN = commercial registration (10 digits). Required for ZATCA when the business is not VAT registered."},
			{"fieldname": "fatoora_id_number", "fieldtype": "Data", "label": "ZATCA Buyer ID Number", "insert_after": "fatoora_id_scheme",
				"mandatory_depends_on": "eval:doc.fatoora_buyer_type=='Business Not VAT Registered' || !!doc.fatoora_id_scheme",
				"description": "Exact format: CRN 10 digits, 700 number 10 digits starting with 7, national ID 10 digits starting with 1, Iqama 10 digits starting with 2."},
		],
	}
	if frappe.db.exists("DocType", "POS Invoice"):
		fields["POS Invoice"] = _invoice_fields()
	fields["Company"] = [
		{"fieldname": "company_name_ar", "fieldtype": "Data", "label": "Company Name (Arabic)", "insert_after": "company_name", "translatable": 0},
		{"fieldname": "cr_number", "fieldtype": "Data", "label": "Commercial Registration No.", "insert_after": "tax_id"},
		{"fieldname": "cr_expiry", "fieldtype": "Date", "label": "CR Expiry Date", "insert_after": "cr_number"},
	]
	if frappe.db.exists("DocType", "UOM"):
		fields["UOM"] = [
			{"fieldname": "fatoora_unit_code", "fieldtype": "Data", "label": "ZATCA Unit Code (UN/ECE)", "insert_after": "uom_name",
			 "description": "e.g. C62 (one), KGM, LTR, HUR"},
		]
	create_custom_fields(fields, update=True)
	from neotec_saas.saas_fatoora.uom import ensure_saudi_uoms

	ensure_saudi_uoms()




def _template_fields(after):
	from neotec_saas.saas_fatoora.tax_setup import CATEGORY_OPTIONS

	return [
		{"fieldname": "fatoora_section", "fieldtype": "Section Break", "label": "ZATCA", "insert_after": after, "collapsible": 1},
		{"fieldname": "fatoora_tax_category", "fieldtype": "Select", "label": "ZATCA Tax Category", "options": CATEGORY_OPTIONS,
			"insert_after": "fatoora_section", "description": "Standard 15%, or zero rated / exempt / out of scope with a reason"},
		{"fieldname": "fatoora_exemption_code", "fieldtype": "Select", "label": "ZATCA Exemption Reason", "options": VATEX_OPTIONS,
			"insert_after": "fatoora_tax_category", "depends_on": "eval:doc.fatoora_tax_category && doc.fatoora_tax_category.indexOf('(S)') < 0",
			"description": "Filled on invoices automatically for 0% VAT lines"},
	]
