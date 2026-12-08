"""Idempotent installers / seeders (after_install + after_migrate)."""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from neotec_saas.fatoora.zatca.constants import PAYMENT_MEANS

ROLES = {
	"SaaS Admin": 1,
	"SaaS Customer": 0,
	"Fatoora Manager": 1,
	"Tenant Admin": 1,
}

VATEX_OPTIONS = "\n" + "\n".join(
	[
		"VATEX-SA-29", "VATEX-SA-29-7", "VATEX-SA-30", "VATEX-SA-32", "VATEX-SA-33", "VATEX-SA-34-1", "VATEX-SA-34-2",
		"VATEX-SA-34-3", "VATEX-SA-34-4", "VATEX-SA-34-5", "VATEX-SA-35", "VATEX-SA-36", "VATEX-SA-EDU", "VATEX-SA-HEA",
		"VATEX-SA-MLTRY", "VATEX-SA-OOS",
	]
)


def after_install():
	after_migrate()


def after_migrate():
	ensure_roles()
	ensure_fatoora_fields()
	role = frappe.db.get_single_value("SaaS Settings", "platform_role")
	if role == "Shared Pool":
		from neotec_saas.saas_tenant.isolation import ensure_isolation_fields

		ensure_isolation_fields()
	if role == "Control Plane":
		seed_control_plane()
	frappe.db.commit()


def ensure_roles():
	for role, desk in ROLES.items():
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": desk}).insert(ignore_permissions=True)
		else:
			frappe.db.set_value("Role", role, "desk_access", desk, update_modified=False)


def _invoice_fields():
	return [
		{"fieldname": "fatoora_section", "fieldtype": "Section Break", "label": "ZATCA E-Invoicing", "collapsible": 1, "insert_after": "remarks"},
		{"fieldname": "fatoora_invoice_type", "fieldtype": "Select", "label": "ZATCA Invoice Type", "options": "Auto\nStandard\nSimplified", "default": "Auto", "insert_after": "fatoora_section", "no_copy": 1},
		{"fieldname": "fatoora_payment_means", "fieldtype": "Select", "label": "ZATCA Payment Means", "options": "\n" + "\n".join(PAYMENT_MEANS.keys()), "insert_after": "fatoora_invoice_type"},
		{"fieldname": "fatoora_exemption_code", "fieldtype": "Select", "label": "VAT Exemption Reason (for 0% lines)", "options": VATEX_OPTIONS, "insert_after": "fatoora_payment_means"},
		{"fieldname": "fatoora_reason", "fieldtype": "Small Text", "label": "Credit / Debit Note Reason", "insert_after": "fatoora_exemption_code", "depends_on": "eval:doc.is_return || doc.is_debit_note"},
		{"fieldname": "fatoora_cb", "fieldtype": "Column Break", "insert_after": "fatoora_reason"},
		{"fieldname": "fatoora_status", "fieldtype": "Data", "label": "ZATCA Status", "read_only": 1, "no_copy": 1, "allow_on_submit": 1, "insert_after": "fatoora_cb", "in_standard_filter": 1},
		{"fieldname": "fatoora_uuid", "fieldtype": "Data", "label": "ZATCA UUID", "read_only": 1, "no_copy": 1, "allow_on_submit": 1, "insert_after": "fatoora_status"},
		{"fieldname": "fatoora_invoice", "fieldtype": "Link", "options": "Fatoora Invoice", "label": "ZATCA Record", "read_only": 1, "no_copy": 1, "allow_on_submit": 1, "insert_after": "fatoora_uuid"},
		{"fieldname": "fatoora_qr", "fieldtype": "Long Text", "label": "ZATCA QR", "read_only": 1, "hidden": 1, "no_copy": 1, "allow_on_submit": 1, "insert_after": "fatoora_invoice"},
	]


def ensure_fatoora_fields():
	if not frappe.db.exists("DocType", "Sales Invoice"):
		return
	fields = {
		"Sales Invoice": _invoice_fields(),
		"Address": [
			{"fieldname": "fatoora_building_no", "fieldtype": "Data", "label": "Building No (ZATCA)", "insert_after": "address_line2", "length": 4},
			{"fieldname": "fatoora_district", "fieldtype": "Data", "label": "District (ZATCA)", "insert_after": "fatoora_building_no"},
		],
		"Customer": [
			{"fieldname": "fatoora_id_scheme", "fieldtype": "Select", "label": "ZATCA Buyer ID Type", "options": "\nNAT\nIQA\nPAS\nCRN\nMOM\nMLS\n700\nSAG\nGCC\nTIN\nOTH", "insert_after": "tax_id"},
			{"fieldname": "fatoora_id_number", "fieldtype": "Data", "label": "ZATCA Buyer ID Number", "insert_after": "fatoora_id_scheme"},
		],
	}
	if frappe.db.exists("DocType", "POS Invoice"):
		fields["POS Invoice"] = _invoice_fields()
	create_custom_fields(fields, update=True)


def seed_control_plane():
	"""Starter plans + a bank transfer method so the portal works out of the box."""
	if not frappe.db.count("SaaS Plan"):
		plans = [
			dict(plan_name="Starter", plan_name_ar="المبتدئ", sort_order=1, monthly_price=199, yearly_price=1990, max_users=3, max_companies=1,
				max_storage_mb=2048, tenancy_modes="Shared Database", trial_days=14,
				description="For small shops and freelancers", description_ar="للمحلات الصغيرة والمستقلين",
				features_en="Accounting, Sales, Purchasing, Inventory\nZATCA Phase 1 & 2 e-invoicing\nArabic & English\nEmail support",
				features_ar="المحاسبة والمبيعات والمشتريات والمخزون\nالفوترة الإلكترونية المرحلة الأولى والثانية\nعربي وإنجليزي\nدعم عبر البريد"),
			dict(plan_name="Business", plan_name_ar="الأعمال", sort_order=2, highlight=1, monthly_price=499, yearly_price=4990, max_users=10, max_companies=2,
				max_storage_mb=10240, tenancy_modes="Both", trial_days=14,
				description="Growing SMEs with multiple teams", description_ar="للشركات المتوسطة النامية",
				features_en="Everything in Starter\nDedicated database option\nPOS, HR & Projects\nMulti-company (2)\nPriority support",
				features_ar="كل مزايا المبتدئ\nقاعدة بيانات مستقلة\nنقاط البيع والموارد البشرية والمشاريع\nشركتان\nدعم أولوية"),
			dict(plan_name="Enterprise", plan_name_ar="المؤسسات", sort_order=3, monthly_price=1499, yearly_price=14990, max_users=50, max_companies=10,
				max_storage_mb=51200, tenancy_modes="Dedicated Database", trial_days=14,
				description="Groups and regulated businesses", description_ar="للمجموعات والجهات المنظمة",
				features_en="Dedicated database\nUp to 10 companies\nCustom apps on request\nSLA & onboarding",
				features_ar="قاعدة بيانات مستقلة\nحتى 10 شركات\nتطبيقات مخصصة عند الطلب\nاتفاقية مستوى خدمة وتهيئة"),
		]
		for p in plans:
			frappe.get_doc(dict(doctype="SaaS Plan", currency="SAR", include_zatca=1, enabled=1, is_public=1, apps="erpnext,neotec_saas", **p)).insert(ignore_permissions=True)
	if not frappe.db.exists("SaaS Payment Gateway", "Bank Transfer"):
		frappe.get_doc(
			{
				"doctype": "SaaS Payment Gateway",
				"gateway_name": "Bank Transfer",
				"provider": "Bank Transfer",
				"enabled": 1,
				"sandbox": 0,
				"priority": 99,
				"display_name": "Bank transfer (activation after confirmation)",
				"display_name_ar": "تحويل بنكي (التفعيل بعد التأكيد)",
				"bank_details": "Bank: ...\nIBAN: SA00 0000 0000 0000 0000 0000\nBeneficiary: ...",
			}
		).insert(ignore_permissions=True)
	if frappe.db.exists("DocType", "Customer"):
		create_custom_fields(
			{"Customer": [{"fieldname": "nsaas_customer", "fieldtype": "Link", "options": "SaaS Customer", "label": "SaaS Customer", "read_only": 1, "insert_after": "fatoora_id_number"}]},
			update=True,
		)
