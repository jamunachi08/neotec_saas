frappe.ui.form.on("SaaS Subscription", {
	refresh(frm) {
		if (frm.is_new() || !["Trial", "Active"].includes(frm.doc.status)) return;
		frm.add_custom_button(__("Grant Users / Modules"), () =>
			frappe.prompt(
				[
					{ fieldname: "users", fieldtype: "Int", label: __("Extra Users"), default: 0 },
					{ fieldname: "modules", fieldtype: "Table MultiSelect", label: __("Modules"), options: "SaaS App Module Link" },
					{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 },
				],
				(v) =>
					frappe.call({
						method: "neotec_saas.saas_hub.doctype.saas_subscription.saas_subscription.grant",
						args: { subscription: frm.doc.name, users: v.users, modules: JSON.stringify((v.modules || []).map((r) => r.app_module)), reason: v.reason },
					}).then(() => { frappe.show_alert({ message: __("Granted"), indicator: "green" }); frm.reload_doc(); }),
				__("Grant Users / Modules")
			)
		);
		frm.add_custom_button(__("Grant Free Days"), () =>
			frappe.prompt(
				[
					{ fieldname: "days", fieldtype: "Int", label: __("Days"), reqd: 1, default: 7 },
					{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 },
				],
				(v) =>
					frappe.call({
						method: "neotec_saas.saas_hub.doctype.saas_subscription.saas_subscription.grant_free_days",
						args: { subscription: frm.doc.name, days: v.days, reason: v.reason },
					}).then(() => { frappe.show_alert({ message: __("Free days added"), indicator: "green" }); frm.reload_doc(); }),
				__("Grant Free Days")
			)
		);
	},
});
