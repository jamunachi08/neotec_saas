frappe.ui.form.on("SaaS Tenant", {
	refresh(frm) {
		const color = { Active: "green", Provisioning: "blue", Failed: "red", Suspended: "orange", Pending: "grey" }[frm.doc.status];
		frm.page.set_indicator(__(frm.doc.status), color || "grey");
		if (frm.is_new()) return;
		if (["Pending", "Failed"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Start / Retry Provisioning"), () =>
				frappe.call({ method: "neotec_saas.saas_hub.provisioning.retry", args: { tenant: frm.doc.name } })
					.then((r) => { frappe.show_alert(r.message); frm.reload_doc(); })
			).addClass("btn-primary");
		}
		if (frm.doc.status === "Active" && frm.doc.site_url) {
			frm.add_custom_button(__("Open ERP As Admin"), () =>
				frappe.call({ method: "neotec_saas.saas_hub.doctype.saas_tenant.saas_tenant.open_as_admin", args: { tenant: frm.doc.name } })
					.then((r) => window.open(r.message))
			);
		}
		if (frm.doc.status === "Provisioning") setTimeout(() => frm.reload_doc(), 15000);
	},
});
