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
		seed_catalog()
		seed_access_profiles()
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
			dict(plan_name="Starter", plan_name_ar="المبتدئ", sort_order=1, monthly_price=199, yearly_price=1990, max_users=2, max_companies=1, extra_user_monthly_price=49, extra_user_yearly_price=490,
				max_storage_mb=2048, tenancy_modes="Shared Database", trial_days=14, ai_credits_monthly=2000,
				description="For small shops and freelancers", description_ar="للمحلات الصغيرة والمستقلين",
				features_en="Accounting, Sales, Purchasing, Inventory\nZATCA Phase 1 & 2 e-invoicing\nArabic & English\nEmail support",
				features_ar="المحاسبة والمبيعات والمشتريات والمخزون\nالفوترة الإلكترونية المرحلة الأولى والثانية\nعربي وإنجليزي\nدعم عبر البريد"),
			dict(plan_name="Business", plan_name_ar="الأعمال", sort_order=2, highlight=1, monthly_price=499, yearly_price=4990, max_users=2, max_companies=2, extra_user_monthly_price=39, extra_user_yearly_price=390, free_viewer_users=2,
				max_storage_mb=10240, tenancy_modes="Both", trial_days=14, ai_credits_monthly=10000,
				description="Growing SMEs with multiple teams", description_ar="للشركات المتوسطة النامية",
				features_en="Everything in Starter\nDedicated database option\nPOS, HR & Projects\nMulti-company (2)\nPriority support",
				features_ar="كل مزايا المبتدئ\nقاعدة بيانات مستقلة\nنقاط البيع والموارد البشرية والمشاريع\nشركتان\nدعم أولوية"),
			dict(plan_name="Enterprise", plan_name_ar="المؤسسات", sort_order=3, monthly_price=1499, yearly_price=14990, max_users=2, max_companies=10, extra_user_monthly_price=29, extra_user_yearly_price=290, free_viewer_users=5,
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


# ------------------------------------------------------------------ v1.2 module catalog + access profiles
MODULES = [
	# key, title, title_ar, icon, category, core, erp modules, depends, recommended for, monthly, yearly, requires_app, desc, desc_ar
	("accounting", "Accounting & VAT", "المحاسبة والضريبة", "📊", "Finance", 1, ["Accounts"], [], "", 0, 0, "",
		"Chart of accounts, VAT returns, banking and ZATCA e-invoicing.", "دليل الحسابات والإقرار الضريبي والبنوك والفوترة الإلكترونية."),
	("sales", "Sales & Customers", "المبيعات والعملاء", "🛒", "Sales", 0, ["Selling", "CRM"], ["accounting"],
		"Retail,Wholesale & Distribution,Services,Manufacturing,Construction & Contracting,Restaurants & Cafes,Healthcare,Education,Other", 39, 390, "",
		"Quotations, sales orders, invoices, leads and customers.", "عروض الأسعار وأوامر البيع والفواتير والعملاء المحتملون."),
	("purchasing", "Purchasing", "المشتريات", "🧾", "Operations", 0, ["Buying"], ["accounting"],
		"Retail,Wholesale & Distribution,Manufacturing,Construction & Contracting,Restaurants & Cafes", 39, 390, "",
		"Supplier quotations, purchase orders and supplier invoices.", "عروض الموردين وأوامر الشراء وفواتير الموردين."),
	("inventory", "Inventory", "المخزون", "📦", "Operations", 0, ["Stock"], ["accounting"],
		"Retail,Wholesale & Distribution,Manufacturing,Restaurants & Cafes", 49, 490, "",
		"Items, warehouses, stock transfers, batches and barcodes.", "الأصناف والمستودعات والتحويلات والدُفعات والباركود."),
	("pos", "Point of Sale", "نقاط البيع", "🏪", "Sales", 0, ["Selling"], ["sales", "inventory"], "Retail,Restaurants & Cafes", 49, 490, "",
		"Fast checkout for branches with cashier shifts and ZATCA receipts.", "بيع سريع للفروع مع ورديات الكاشير وإيصالات متوافقة مع الزكاة."),
	("projects", "Projects & Timesheets", "المشاريع وسجلات الوقت", "🗂️", "Operations", 0, ["Projects"], ["accounting"],
		"Services,Construction & Contracting", 39, 390, "",
		"Projects, tasks, timesheets and project profitability.", "المشاريع والمهام وسجلات الوقت وربحية المشاريع."),
	("assets", "Fixed Assets", "الأصول الثابتة", "🏢", "Finance", 0, ["Assets"], ["accounting"], "Construction & Contracting,Manufacturing,Healthcare", 29, 290, "",
		"Asset register, depreciation and maintenance.", "سجل الأصول والإهلاك والصيانة."),
	("support", "Service & Maintenance", "الخدمة والصيانة", "🛠️", "Operations", 0, ["Support", "Maintenance"], ["sales"], "Services", 29, 290, "",
		"Service tickets, warranty claims and maintenance visits.", "تذاكر الخدمة ومطالبات الضمان وزيارات الصيانة."),
	("manufacturing", "Manufacturing", "التصنيع", "🏭", "Industry", 0, ["Manufacturing", "Subcontracting", "Quality Management"], ["inventory", "purchasing"],
		"Manufacturing", 149, 1490, "", "Bills of materials, work orders, job cards and quality.", "قوائم المواد وأوامر العمل وبطاقات التشغيل والجودة."),
	("hr", "HR & Payroll", "الموارد البشرية والرواتب", "👥", "People", 0, ["HR", "Payroll"], ["accounting"], "", 99, 990, "hrms",
		"Employees, attendance, leave and payroll with GOSI.", "الموظفون والحضور والإجازات والرواتب مع التأمينات."),
]

PLAN_MODULES = {
	"Starter": ["accounting", "sales", "purchasing", "inventory", "pos"],
	"Business": ["accounting", "sales", "purchasing", "inventory", "pos", "projects", "assets", "support"],
	"Enterprise": [m[0] for m in MODULES],
}


def seed_catalog():
	if not frappe.db.exists("DocType", "SaaS App Module") or frappe.db.count("SaaS App Module"):
		return
	for i, (key, t, ta, icon, cat, core, erp, deps, rec, pm, py, app, d, da) in enumerate(MODULES):
		doc = frappe.get_doc(
			{
				"doctype": "SaaS App Module", "module_key": key, "title": t, "title_ar": ta, "icon": icon, "category": cat,
				"is_core": core, "enabled": 1, "sort_order": i + 1, "requires_app": app, "recommended_for": rec,
				"addon_monthly_price": pm, "addon_yearly_price": py, "trial_days": 0 if core else 14,
				"description": d, "description_ar": da, "erp_modules": [{"module": m} for m in erp],
			}
		)
		doc.flags.ignore_links = True
		doc.insert(ignore_permissions=True)
	for i, (key, *_rest) in enumerate(MODULES):
		deps = MODULES[i][7]
		if deps:
			doc = frappe.get_doc("SaaS App Module", key)
			doc.set("depends_on", [{"app_module": k} for k in deps])
			doc.flags.ignore_links = True
			doc.save(ignore_permissions=True)
	# plans: give every plan an explicit module list so nothing a customer has today disappears
	all_keys = [m[0] for m in MODULES]
	for name in frappe.get_all("SaaS Plan", pluck="name"):
		p = frappe.get_doc("SaaS Plan", name)
		if p.included_app_modules:
			continue
		apps = {a.strip() for a in (p.apps or "").split(",")}
		keys = PLAN_MODULES.get(name)
		if not keys:
			legacy = {r.module for r in p.modules or []}
			keys = [m[0] for m in MODULES if not legacy or set(m[6]) & legacy]
		keys = [k for k in keys if k in all_keys and (not dict((m[0], m[11]) for m in MODULES)[k] or dict((m[0], m[11]) for m in MODULES)[k] in apps)]
		p.set("included_app_modules", [{"app_module": k} for k in keys])
		p.allow_addon_modules = 1
		p.save(ignore_permissions=True)


PROFILES = [
	# key, title, title_ar, icon, module, admin, view_only, roles, limits, conflicts, desc, desc_ar
	("company_admin", "Company Administrator", "مدير الشركة", "👑", "", 1, 0,
		["System Manager", "Accounts Manager", "Accounts User", "Sales Manager", "Sales User", "Purchase Manager", "Purchase User",
			"Stock Manager", "Stock User", "Item Manager", "Projects User", "Fatoora Manager", "Tenant Admin"],
		["Company"], [], "Full access, manages users and settings.", "صلاحيات كاملة وإدارة المستخدمين والإعدادات."),
	("accountant", "Accountant", "محاسب", "📊", "accounting", 0, 0, ["Accounts User", "Accounts Manager", "Fatoora Manager"],
		["Company", "Branch", "Cost Center"], [], "Journals, payments, VAT and ZATCA.", "القيود والمدفوعات والضريبة والفوترة الإلكترونية."),
	("accounts_clerk", "Accounts Clerk", "موظف حسابات", "🧮", "accounting", 0, 0, ["Accounts User"],
		["Company", "Branch", "Cost Center"], [], "Records invoices and payments.", "تسجيل الفواتير والمدفوعات."),
	("auditor", "Auditor (view-only)", "مدقق (عرض فقط)", "🔍", "accounting", 0, 1, ["Auditor"],
		["Company"], [], "Reads accounts and reports, changes nothing.", "يطّلع على الحسابات والتقارير دون أي تعديل."),
	("sales_rep", "Sales Representative", "مندوب مبيعات", "🤝", "sales", 0, 0, ["Sales User"],
		["Company", "Branch", "Territory", "Warehouse"], [], "Quotations, orders and invoices for their customers.", "عروض الأسعار والطلبات والفواتير لعملائه."),
	("sales_manager", "Sales Manager", "مدير المبيعات", "📈", "sales", 0, 0, ["Sales Manager", "Sales User"],
		["Company", "Branch", "Territory"], [], "All sales, pricing and customers.", "جميع المبيعات والأسعار والعملاء."),
	("cashier", "Cashier", "كاشير", "🏪", "pos", 0, 0, ["Sales User"],
		["Company", "Branch", "Warehouse", "POS Profile"], ["accountant"], "Sells at the POS of their branch.", "البيع من نقطة البيع في فرعه."),
	("purchaser", "Purchasing Officer", "مسؤول مشتريات", "🧾", "purchasing", 0, 0, ["Purchase User"],
		["Company", "Branch", "Warehouse", "Cost Center"], ["accountant", "storekeeper"], "Purchase requests, orders and supplier invoices.", "طلبات وأوامر الشراء وفواتير الموردين."),
	("purchase_manager", "Purchasing Manager", "مدير المشتريات", "🛍️", "purchasing", 0, 0, ["Purchase Manager", "Purchase User"],
		["Company", "Branch"], [], "Approves purchasing and manages suppliers.", "اعتماد المشتريات وإدارة الموردين."),
	("storekeeper", "Storekeeper", "أمين مستودع", "📦", "inventory", 0, 0, ["Stock User"],
		["Company", "Branch", "Warehouse"], [], "Receipts, deliveries and stock transfers.", "الاستلام والتسليم والتحويلات المخزنية."),
	("stock_manager", "Inventory Manager", "مدير المخزون", "🏬", "inventory", 0, 0, ["Stock Manager", "Stock User", "Item Manager"],
		["Company", "Branch", "Warehouse"], [], "Items, prices, warehouses and stock counts.", "الأصناف والأسعار والمستودعات والجرد."),
	("production", "Production Supervisor", "مشرف إنتاج", "🏭", "manufacturing", 0, 0, ["Manufacturing User", "Stock User"],
		["Company", "Warehouse"], [], "Work orders, job cards and material transfers.", "أوامر العمل وبطاقات التشغيل وتحويل المواد."),
	("project_user", "Project Team", "فريق المشاريع", "🗂️", "projects", 0, 0, ["Projects User"],
		["Company", "Branch", "Cost Center"], [], "Tasks and timesheets.", "المهام وسجلات الوقت."),
	("service_agent", "Service Agent", "موظف خدمة", "🛠️", "support", 0, 0, ["Support Team", "Maintenance User"],
		["Company", "Branch", "Territory"], [], "Tickets, warranty claims and visits.", "التذاكر ومطالبات الضمان والزيارات."),
	("hr_officer", "HR Officer", "موظف موارد بشرية", "👥", "hr", 0, 0, ["HR User", "HR Manager"],
		["Company", "Branch"], [], "Employees, attendance, leave and payroll.", "الموظفون والحضور والإجازات والرواتب."),
	("employee", "Employee Self-service", "خدمة ذاتية للموظف", "🙋", "hr", 0, 0, ["Employee"],
		["Company"], [], "Own leave, attendance and expense claims.", "إجازاته وحضوره ومطالبات المصروفات الخاصة به."),
]


def seed_access_profiles():
	if not frappe.db.exists("DocType", "SaaS Access Profile") or frappe.db.count("SaaS Access Profile"):
		return
	limit_field = {"Company": "restrict_company", "Branch": "restrict_branch", "Warehouse": "restrict_warehouse",
		"Cost Center": "restrict_cost_center", "Territory": "restrict_territory", "POS Profile": "restrict_pos_profile"}
	for i, (key, t, ta, icon, mod, admin, vo, roles, limits, _c, d, da) in enumerate(PROFILES):
		doc = frappe.get_doc(
			{
				"doctype": "SaaS Access Profile", "profile_key": key, "title": t, "title_ar": ta, "icon": icon,
				"app_module": mod or None, "is_admin": admin, "view_only": vo, "enabled": 1, "sort_order": i + 1,
				"description": d, "description_ar": da, "roles": [{"role": r} for r in roles],
				**{f: int(k in limits) for k, f in limit_field.items()},
			}
		)
		doc.flags.ignore_links = True
		doc.insert(ignore_permissions=True)
	for key, *rest in PROFILES:
		conflicts = rest[8]
		if conflicts:
			doc = frappe.get_doc("SaaS Access Profile", key)
			doc.set("conflicts_with", [{"profile": c} for c in conflicts])
			doc.save(ignore_permissions=True)
