frappe.ui.form.on("SaaS Customer", {
	refresh(frm) {
		if (frm.is_new()) return;
		frm.add_custom_button(__("Adjust Wallet"), () =>
			frappe.prompt(
				[
					{ fieldname: "amount", fieldtype: "Currency", label: __("Amount (negative to debit)"), reqd: 1 },
					{ fieldname: "remarks", fieldtype: "Small Text", label: __("Remarks"), reqd: 1 },
				],
				(v) =>
					frappe.call({
						method: "neotec_saas.saas_hub.doctype.saas_customer.saas_customer.adjust_wallet",
						args: { customer: frm.doc.name, amount: v.amount, remarks: v.remarks },
					}).then((r) => { frappe.show_alert(__("New balance: {0}", [format_currency(r.message, "SAR")])); frm.reload_doc(); }),
				__("Wallet Adjustment")
			)
		);
		frm.add_custom_button(__("Tenants"), () => frappe.set_route("List", "SaaS Tenant", { customer: frm.doc.name }), __("View"));
		frm.add_custom_button(__("Invoices"), () => frappe.set_route("List", "SaaS Invoice", { customer: frm.doc.name }), __("View"));
		frm.add_custom_button(__("Wallet Ledger"), () => frappe.set_route("List", "SaaS Wallet Transaction", { customer: frm.doc.name }), __("View"));
	},
});
