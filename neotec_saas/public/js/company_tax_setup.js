frappe.ui.form.on("Company", {
	refresh(frm) {
		if (frm.is_new() || !frappe.user.has_role(["System Manager", "Fatoora Manager", "Accounts Manager"])) return;
		frm.add_custom_button(__("Create KSA Tax Templates"), () => nsaas_fatoora.tax_setup_dialog(frm.doc.name), __("ZATCA"));
	},
});
