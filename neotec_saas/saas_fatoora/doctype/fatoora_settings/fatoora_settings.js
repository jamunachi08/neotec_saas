frappe.ui.form.on("Fatoora Settings", {
	setup(frm) {
		frm.set_query("account", "vat_accounts", (doc, cdt, cdn) => {
			const row = locals[cdt][cdn];
			return { filters: { company: row.company, account_type: "Tax", is_group: 0 } };
		});
		frm.set_query("account", "retention_accounts", (doc, cdt, cdn) => {
			const row = locals[cdt][cdn];
			return { filters: { company: row.company, is_group: 0, root_type: "Asset" } };
		});
	},
	refresh(frm) {
		const c = { Healthy: "green", Attention: "orange", Critical: "red" }[frm.doc.health_status] || "gray";
		frm.page.set_indicator(__(frm.doc.health_status || "Not Checked"), c);
		if (frm.doc.other_zatca_apps)
			frm.dashboard.set_headline_alert(
				__("Another ZATCA app is installed on this site: {0}. Make sure only one app sends each company's invoices to ZATCA.", [frm.doc.other_zatca_apps]),
				"orange"
			);
		frm.add_custom_button(__("ZATCA Monitor"), () => frappe.set_route("zatca-monitor"));
		frm.add_custom_button(__("Run Health Check"), () =>
			frappe.call({ method: "neotec_saas.saas_fatoora.monitor.health_check", freeze: true, args: { notify: 0 } }).then(() => frm.reload_doc())
		);
		frm.add_custom_button(__("API Log"), () => frappe.set_route("List", "Fatoora API Log"));
		frm.add_custom_button(__("Create KSA Tax Templates"), () => nsaas_fatoora.tax_setup_dialog(null, () => frm.reload_doc()), __("Setup"));
	},
});
