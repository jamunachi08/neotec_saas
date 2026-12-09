from neotec_saas.saas_tenant.isolation_list import GUARDED_DOCTYPES, PROTECTED_SINGLES, scrub

app_name = "neotec_saas"
app_title = "Neotec SaaS Hub"
app_publisher = "Neotec Integrated Solutions"
app_description = "Self-service SaaS for ERPNext in KSA/GCC: signup, billing, wallet, payment gateways, site-per-tenant or shared-database provisioning, and ZATCA Phase 1 & 2."
app_email = "support@neotec.ai"
app_license = "Proprietary"
app_icon = "octicon octicon-cloud"
app_color = "#0f766e"

required_apps = ["erpnext"]

app_include_js = [
	"/assets/neotec_saas/js/nsaas_desk.js",
	"/assets/neotec_saas/js/fatoora_invoice_form.js",
	"/assets/neotec_saas/js/nsaas_ai.js",
]

after_install = "neotec_saas.install.after_install"
after_migrate = "neotec_saas.install.after_migrate"

boot_session = "neotec_saas.saas_tenant.guard.boot_session"
before_request = ["neotec_saas.saas_tenant.guard.before_request"]

doc_events = {
	"Sales Invoice": {
		"on_submit": "neotec_saas.fatoora.events.on_submit",
		"before_cancel": "neotec_saas.fatoora.events.before_cancel",
	},
	"POS Invoice": {
		"on_submit": "neotec_saas.fatoora.events.on_submit",
		"before_cancel": "neotec_saas.fatoora.events.before_cancel",
	},
	"User": {
		"validate": [
			"neotec_saas.saas_tenant.guard.check_user_limit",
			"neotec_saas.saas_tenant.guard.apply_blocks_to_new_user",
		],
		"on_update": "neotec_saas.saas_tenant.isolation.on_user_update",
	},
	"Company": {"before_insert": "neotec_saas.saas_tenant.guard.check_company_limit"},
	"*": {
		"before_insert": [
			"neotec_saas.saas_tenant.isolation.stamp",
			"neotec_saas.saas_tenant.guard.block_if_read_only",
		],
		"validate": [
			"neotec_saas.saas_tenant.isolation.guard_update",
			"neotec_saas.saas_tenant.guard.block_if_read_only",
		],
		"on_trash": "neotec_saas.saas_tenant.guard.block_if_read_only",
	},
}

# Shared-database isolation (no-ops unless SaaS Settings.platform_role == "Shared Pool")
permission_query_conditions = {dt: f"neotec_saas.saas_tenant.isolation.pqc_{scrub(dt)}" for dt in GUARDED_DOCTYPES}
has_permission = {dt: "neotec_saas.saas_tenant.isolation.has_permission" for dt in GUARDED_DOCTYPES + PROTECTED_SINGLES}

scheduler_events = {
	"cron": {
		"* * * * *": ["neotec_saas.saas_hub.provisioning.tick"],
		"*/10 * * * *": ["neotec_saas.fatoora.events.retry_pending"],
	},
	"hourly": ["neotec_saas.saas_hub.tasks.hourly", "neotec_saas.fatoora.events.alert_unsent"],
	"daily": [
		"neotec_saas.saas_hub.tasks.daily",
		"neotec_saas.fatoora.onboarding.certificate_expiry_alerts",
	],
}

jinja = {
	"methods": [
		"neotec_saas.fatoora.utils.invoice_qr_image",
		"neotec_saas.fatoora.utils.qr_image",
	]
}

website_route_rules = [
	{"from_route": "/pricing", "to_route": "saas"},
]
