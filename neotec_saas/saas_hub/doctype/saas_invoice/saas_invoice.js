frappe.ui.form.on("SaaS Invoice", {
	refresh(frm) {
		const color = { Paid: "green", Unpaid: "orange", Overdue: "red", Cancelled: "grey" }[frm.doc.status] || "blue";
		frm.page.set_indicator(__(frm.doc.status), color);
		if (!frm.is_new() && ["Unpaid", "Overdue"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Record Offline Payment"), () =>
				frappe.prompt(
					{ fieldname: "reference", fieldtype: "Data", label: __("Reference (bank transfer no. etc.)") },
					(v) =>
						frappe.call({
							method: "neotec_saas.saas_hub.doctype.saas_invoice.saas_invoice.mark_paid_manually",
							args: { invoice: frm.doc.name, reference: v.reference },
							freeze: true,
						}).then(() => frm.reload_doc())
				)
			);
		}
	},
});
