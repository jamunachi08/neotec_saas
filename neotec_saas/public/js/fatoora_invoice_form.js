// Shared by Sales Invoice and POS Invoice forms
(function () {
	const OK = ["Cleared", "Cleared with Warnings", "Reported", "Reported with Warnings", "Phase 1"];
	const handler = {
		refresh(frm) {
			const s = frm.doc.fatoora_status;
			if (!s || frm.doc.docstatus !== 1) return;
			frm.dashboard.add_indicator(__("ZATCA: {0}", [__(s)]), OK.includes(s) ? "green" : s === "Rejected" ? "red" : "orange");
			if (!OK.includes(s)) {
				frm.add_custom_button(__("Resend to ZATCA"), () =>
					frappe.call({
						method: "neotec_saas.fatoora.events.resend_for_invoice",
						args: { doctype: frm.doctype, name: frm.doc.name },
						freeze: true,
					}).then((r) => { frappe.show_alert(__("ZATCA: {0}", [r.message])); frm.reload_doc(); }),
					__("ZATCA")
				);
			}
			if (frm.doc.fatoora_invoice && s !== "Phase 1") {
				frm.add_custom_button(__("PDF/A-3 with XML"), () => {
					window.open(`/api/method/neotec_saas.fatoora.pdf.download?doctype=${encodeURIComponent(frm.doctype)}&name=${encodeURIComponent(frm.doc.name)}`);
				}, __("ZATCA"));
			}
			if (frm.doc.fatoora_invoice) {
				frm.add_custom_button(__("ZATCA Log"), () => frappe.set_route("Form", "Fatoora Invoice", frm.doc.fatoora_invoice), __("ZATCA"));
			}
		},
	};
	frappe.ui.form.on("Sales Invoice", handler);
	frappe.ui.form.on("POS Invoice", handler);
})();
