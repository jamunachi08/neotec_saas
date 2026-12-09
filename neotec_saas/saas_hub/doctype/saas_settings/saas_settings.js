frappe.ui.form.on("SaaS Settings", {
	refresh(frm) {
		const role = frm.doc.platform_role;
		frm.dashboard.set_headline(
			{
				"Control Plane": __("This site sells plans, takes payments and provisions customer ERPs. Customers sign up at <a href='/saas'>/saas</a>."),
				"Dedicated Tenant": __("This site is one customer's ERP, managed by {0}.", [frm.doc.control_plane_url || __("a control plane")]),
				"Shared Pool": __("This site hosts many customer companies in one database. Paste the shared secret into the SaaS Pool Site record on the control plane."),
				Standalone: __("Standalone: only the ZATCA (Fatoora) features are active."),
			}[role] || ""
		);
		if (["Shared Pool", "Dedicated Tenant"].includes(role)) {
			frm.add_custom_button(__("Generate Shared Secret"), () =>
				frappe.confirm(__("Generate a new secret? The control plane must be updated with it."), () =>
					frappe.call("neotec_saas.saas_hub.doctype.saas_settings.saas_settings.generate_secret").then((r) => {
						frappe.msgprint({
							title: __("Copy this secret now"),
							message: `<code style="user-select:all">${r.message}</code>`,
						});
						frm.reload_doc();
					})
				)
			);
		}
		if (role === "Control Plane") {
			frm.add_custom_button(__("Open Signup Page"), () => window.open("/signup"));
			frm.add_custom_button(__("Open Pricing Page"), () => window.open("/saas"));
			frm.add_custom_button(__("Edit Website & Theme"), () => frappe.set_route("Form", "SaaS Website"));
			frm.add_custom_button(__("Offers"), () => frappe.set_route("List", "SaaS Offer"));
		}
	},
});
