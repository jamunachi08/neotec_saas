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
	seed_website()
	seed_ai_agents()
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
	fields["Company"] = [
		{"fieldname": "company_name_ar", "fieldtype": "Data", "label": "Company Name (Arabic)", "insert_after": "company_name", "translatable": 0},
		{"fieldname": "nsaas_business_type", "fieldtype": "Data", "label": "Business Type", "insert_after": "company_name_ar", "read_only": 1},
		{"fieldname": "cr_number", "fieldtype": "Data", "label": "Commercial Registration No.", "insert_after": "tax_id"},
		{"fieldname": "cr_expiry", "fieldtype": "Date", "label": "CR Expiry Date", "insert_after": "cr_number"},
	]
	if frappe.db.exists("DocType", "UOM"):
		fields["UOM"] = [
			{"fieldname": "fatoora_unit_code", "fieldtype": "Data", "label": "ZATCA Unit Code (UN/ECE)", "insert_after": "uom_name",
			 "description": "e.g. C62 (one), KGM, LTR, HUR"},
		]
	create_custom_fields(fields, update=True)
	from neotec_saas.fatoora.uom import ensure_saudi_uoms

	ensure_saudi_uoms()


def seed_control_plane():
	"""Starter plans + a bank transfer method so the portal works out of the box."""
	if not frappe.db.count("SaaS Plan"):
		plans = [
			dict(plan_name="Starter", plan_name_ar="المبتدئ", sort_order=1, monthly_price=199, yearly_price=1990, max_users=3, max_companies=1,
				max_storage_mb=2048, tenancy_modes="Shared Database", trial_days=14, ai_credits_monthly=2000,
				description="For small shops and freelancers", description_ar="للمحلات الصغيرة والمستقلين",
				features_en="Accounting, Sales, Purchasing, Inventory\nZATCA Phase 1 & 2 e-invoicing\nArabic & English\nEmail support",
				features_ar="المحاسبة والمبيعات والمشتريات والمخزون\nالفوترة الإلكترونية المرحلة الأولى والثانية\nعربي وإنجليزي\nدعم عبر البريد"),
			dict(plan_name="Business", plan_name_ar="الأعمال", sort_order=2, highlight=1, monthly_price=499, yearly_price=4990, max_users=10, max_companies=2,
				max_storage_mb=10240, tenancy_modes="Both", trial_days=14, ai_credits_monthly=10000,
				description="Growing SMEs with multiple teams", description_ar="للشركات المتوسطة النامية",
				features_en="Everything in Starter\nDedicated database option\nPOS, HR & Projects\nMulti-company (2)\nPriority support",
				features_ar="كل مزايا المبتدئ\nقاعدة بيانات مستقلة\nنقاط البيع والموارد البشرية والمشاريع\nشركتان\nدعم أولوية"),
			dict(plan_name="Enterprise", plan_name_ar="المؤسسات", sort_order=3, monthly_price=1499, yearly_price=14990, max_users=50, max_companies=10,
				max_storage_mb=51200, tenancy_modes="Dedicated Database", trial_days=14, ai_credits_monthly=50000,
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


def seed_website():
	"""Default feature cards, steps and FAQ so the home page is complete on day one (only if empty)."""
	if not frappe.db.exists("DocType", "SaaS Website"):
		return
	w = frappe.get_single("SaaS Website")
	if w.features or w.steps or w.faq:
		return
	for icon, te, ta, xe, xa in [
		("🧾", "ZATCA Phase 1 & 2", "الفوترة الإلكترونية 1 و 2", "Connect once with your Fatoora OTP; every invoice is signed, cleared or reported automatically.", "اربط مرة واحدة برمز OTP، وكل فاتورة تُوقّع وتُعتمد أو يُبلّغ عنها تلقائياً."),
		("📊", "Accounting & VAT", "المحاسبة والضريبة", "Saudi chart of accounts, 15% VAT templates and VAT return ready.", "دليل حسابات وقوالب ضريبة 15% وإقرار ضريبي جاهز."),
		("🛒", "Sales, POS & Inventory", "المبيعات ونقاط البيع والمخزون", "Quotations to invoices, branches, warehouses and barcode POS.", "من عروض الأسعار إلى الفواتير، فروع ومستودعات ونقاط بيع بالباركود."),
		("🌐", "Arabic & English", "عربي وإنجليزي", "Every screen, email and invoice in both languages, right-to-left ready.", "كل الشاشات والرسائل والفواتير باللغتين ومن اليمين لليسار."),
		("🔒", "Your own database", "قاعدة بيانات مستقلة", "Choose a dedicated database or an economical shared plan.", "اختر قاعدة بيانات مستقلة أو باقة مشتركة اقتصادية."),
		("💳", "Local payments", "مدفوعات محلية", "mada, Apple Pay, STC Pay, cards, wallet or bank transfer.", "مدى وApple Pay وSTC Pay والبطاقات والمحفظة أو التحويل البنكي."),
		("✨", "Neotec AI copilot", "مساعد Neotec الذكي", "Ask about sales, cash and stock in Arabic or English; it prepares quotations and invoices for you to confirm.", "اسأل عن المبيعات والنقد والمخزون بالعربية أو الإنجليزية، ويجهّز لك عروض الأسعار والفواتير لتؤكدها."),
		("📄", "Scan supplier invoices", "مسح فواتير الموردين", "Snap a photo of a supplier invoice; AI reads it, checks the VAT number and totals, and drafts the purchase invoice.", "صوّر فاتورة المورد، ويقرأها الذكاء الاصطناعي ويتحقق من الرقم الضريبي والإجماليات ويجهّز فاتورة الشراء."),
	]:
		w.append("features", {"icon": icon, "title_en": te, "title_ar": ta, "text_en": xe, "text_ar": xa})
	for icon, te, ta, xe, xa in [
		("1", "Create your account", "أنشئ حسابك", "Email, mobile and a password. We verify your email with a one-time code.", "البريد والجوال وكلمة المرور، ونتحقق من بريدك برمز لمرة واحدة."),
		("2", "Name your company", "أدخل اسم شركتك", "Pick a plan and an address. Accounts, VAT and ZATCA settings are prepared for you.", "اختر الباقة والعنوان، ونجهز الحسابات والضريبة وإعدادات الزكاة."),
		("3", "Connect ZATCA & invoice", "اربط فاتورة وابدأ", "Paste the OTP from the Fatoora portal once and start invoicing.", "الصق رمز OTP من بوابة فاتورة مرة واحدة وابدأ الفوترة."),
	]:
		w.append("steps", {"icon": icon, "title_en": te, "title_ar": ta, "text_en": xe, "text_ar": xa})
	for te, ta, xe, xa in [
		("Is it ready for ZATCA Phase 2?", "هل النظام جاهز للمرحلة الثانية؟", "Yes. B2B invoices are cleared before they are issued and B2C invoices are reported within minutes.", "نعم. تُعتمد فواتير المنشآت قبل إصدارها ويُبلّغ عن الفواتير المبسطة خلال دقائق."),
		("Can I try it for free?", "هل يمكنني التجربة مجاناً؟", "Every plan starts with a free trial. No card is needed.", "كل باقة تبدأ بتجربة مجانية دون الحاجة لبطاقة."),
		("Where is my data?", "أين تُحفظ بياناتي؟", "Each plan shows where it is hosted. Dedicated plans get their own database.", "تعرض كل باقة مكان الاستضافة، والباقات المستقلة لها قاعدة بيانات خاصة."),
		("What can the AI do, and is my data safe?", "ماذا يفعل الذكاء الاصطناعي وهل بياناتي آمنة؟", "It answers questions and prepares drafts using only what your user may see. It never saves, submits or pays anything without your click, and every action is logged.", "يجيب ويجهّز المسودات باستخدام ما يحق لك رؤيته فقط، ولا يحفظ أو يعتمد أو يدفع شيئاً دون نقرتك، وكل إجراء مسجّل."),
		("How do I pay?", "كيف أدفع؟", "By mada, Apple Pay, STC Pay, card, wallet balance or bank transfer.", "عبر مدى أو Apple Pay أو STC Pay أو البطاقة أو رصيد المحفظة أو التحويل البنكي."),
	]:
		w.append("faq", {"title_en": te, "title_ar": ta, "text_en": xe, "text_ar": xa})
	w.flags.ignore_permissions = True
	w.save()


AGENTS = [
	dict(agent_name="Business Copilot", agent_name_ar="مساعد الأعمال", icon="✨", is_default=1,
		description="Answers questions about sales, customers, stock and cash, and prepares drafts.",
		description_ar="يجيب عن أسئلة المبيعات والعملاء والمخزون والنقد ويجهّز المسودات.",
		tools="business_snapshot\nlist_records\nget_record\naggregate\nknowledge_search\nexplain_zatca\npropose_draft\nopen_view",
		starter_prompts="How are sales this month?\nWhich customers have overdue invoices?\nTop 5 selling items this month\nCreate a quotation for a customer",
		starter_prompts_ar="كيف المبيعات هذا الشهر؟\nمن العملاء الذين لديهم فواتير متأخرة؟\nأفضل 5 أصناف مبيعاً هذا الشهر\nأنشئ عرض سعر لعميل"),
	dict(agent_name="Sales Assistant", agent_name_ar="مساعد المبيعات", icon="🤝",
		description="Leads, quotations and follow-ups.", description_ar="العملاء المحتملون وعروض الأسعار والمتابعة.",
		tools="list_records\nget_record\naggregate\nknowledge_search\npropose_draft\nopen_view",
		draft_doctypes="Lead\nCustomer\nQuotation\nSales Order\nToDo",
		starter_prompts="Open quotations older than 7 days\nNew leads this week\nDraft a quotation",
		starter_prompts_ar="عروض الأسعار المفتوحة منذ أكثر من 7 أيام\nالعملاء المحتملون الجدد هذا الأسبوع\nجهّز عرض سعر"),
	dict(agent_name="VAT & ZATCA Accountant", agent_name_ar="محاسب الضريبة والفوترة", icon="🧾",
		description="VAT totals, ZATCA rejections and how to fix them.", description_ar="إجماليات الضريبة ورفض الهيئة وطريقة الإصلاح.",
		tools="business_snapshot\nlist_records\nget_record\naggregate\nexplain_zatca\nknowledge_search\nopen_view",
		draft_doctypes="", instructions="Explain ZATCA errors in plain words and list the exact fields to correct. Remind that cleared invoices are corrected with a credit note, never cancelled.",
		starter_prompts="Which invoices did ZATCA reject and why?\nVAT collected this month\nAny B2C invoices close to the 24-hour limit?",
		starter_prompts_ar="ما الفواتير التي رفضتها الهيئة ولماذا؟\nالضريبة المحصلة هذا الشهر\nهل توجد فواتير مبسطة قريبة من مهلة 24 ساعة؟"),
	dict(agent_name="Purchasing Clerk", agent_name_ar="موظف المشتريات", icon="📦",
		description="Suppliers, purchase orders and bills.", description_ar="الموردون وأوامر الشراء والفواتير.",
		tools="list_records\nget_record\naggregate\npropose_draft\nopen_view",
		draft_doctypes="Supplier\nPurchase Order\nPurchase Invoice\nMaterial Request",
		starter_prompts="Unpaid supplier bills\nItems below reorder level\nDraft a purchase order",
		starter_prompts_ar="فواتير الموردين غير المسددة\nأصناف تحت حد إعادة الطلب\nجهّز أمر شراء"),
]


def seed_ai_agents():
	if not frappe.db.exists("DocType", "Neotec AI Agent") or frappe.db.count("Neotec AI Agent"):
		return
	for a in AGENTS:
		frappe.get_doc(dict(doctype="Neotec AI Agent", enabled=1, **a)).insert(ignore_permissions=True)
