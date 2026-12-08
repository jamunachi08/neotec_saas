frappe.ui.form.on("SaaS Payment", {
	refresh(frm) {
		if (frm.is_new() || frm.doc.processed) return;
		if (frm.doc.method === "Bank Transfer" || frm.doc.method === "Manual") {
			frm.add_custom_button(__("Mark Transfer Received"), () =>
				frappe.confirm(__("Confirm the money is in the bank account?"), () =>
					frappe.call({ method: "neotec_saas.saas_hub.doctype.saas_payment.saas_payment.mark_received", args: { payment: frm.doc.name }, freeze: true })
						.then(() => frm.reload_doc())
				)
			).addClass("btn-primary");
		} else if (frm.doc.gateway) {
			frm.add_custom_button(__("Check With Gateway"), () =>
				frappe.call({ method: "neotec_saas.saas_hub.doctype.saas_payment.saas_payment.reverify", args: { payment: frm.doc.name }, freeze: true })
					.then((r) => { frappe.show_alert(r.message); frm.reload_doc(); })
			);
		}
	},
});
