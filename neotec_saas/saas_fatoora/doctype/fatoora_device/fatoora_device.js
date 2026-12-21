frappe.ui.form.on("Fatoora Device", {
	setup(frm) {
		frappe.realtime.on("fatoora_onboarding", (d) => {
			if (d.device !== frm.doc.name) return;
			if (d.progress === -1) {
				frappe.hide_progress();
				frappe.msgprint({ title: __("ZATCA onboarding failed"), message: d.message, indicator: "red" });
				frm.reload_doc();
			} else if (d.progress === 100) {
				frappe.hide_progress();
				frappe.show_alert({ message: d.message || __("Connected to ZATCA"), indicator: "green" }, 7);
				frm.reload_doc();
			} else {
				frappe.show_progress(__("Connecting to ZATCA"), d.progress || 0, 100, d.message);
			}
		});
	},

	company(frm) {
		if (!frm.doc.company || !frm.is_new()) return;
		frappe.call({
			method: "neotec_saas.saas_fatoora.doctype.fatoora_device.fatoora_device.prefill_from_company",
			args: { company: frm.doc.company },
		}).then((r) => {
			Object.entries(r.message || {}).forEach(([k, v]) => v && !frm.doc[k] && frm.set_value(k, v));
			if (!frm.doc.device_name) frm.set_value("device_name", `${frm.doc.company} - Main`);
		});
	},

	refresh(frm) {
		const colors = { Active: "green", Failed: "red", "Not Onboarded": "orange" };
		frm.page.set_indicator(__(frm.doc.status), colors[frm.doc.status] || "blue");
		if (frm.is_new() || !frm.doc.phase.startsWith("Phase 2")) return;

		if (frm.doc.status === "Active" && frm.doc.production_token) {
			const days = frm.doc.certificate_expiry ? moment(frm.doc.certificate_expiry).diff(moment(), "days") : null;
			if (days !== null && days <= 60)
				frm.dashboard.set_headline_alert(days < 0 ? __("The ZATCA certificate has expired. Renew it now.") : __("The ZATCA certificate expires in {0} days.", [days]), days < 15 ? "red" : "orange");
			frm.add_custom_button(__("Renew Certificate"), () => {
				const d = new frappe.ui.Dialog({
					title: __("Renew ZATCA certificate"),
					fields: [
						{ fieldtype: "HTML", options: `<p class="text-muted">${__("On fatoora.zatca.gov.sa choose Renew Existing Solution Unit, generate an OTP and paste it here. The invoice counter and chain continue unchanged.")}</p>` },
						{ fieldname: "otp", fieldtype: "Data", label: "OTP", reqd: 1, default: frm.doc.environment === "Sandbox" ? "123345" : "" },
					],
					primary_action_label: __("Renew"),
					primary_action(v) {
						d.hide();
						frappe.call({ method: "neotec_saas.saas_fatoora.onboarding.start_renewal", args: { device: frm.doc.name, otp: v.otp } })
							.then(() => frappe.show_progress(__("Renewing certificate"), 5, 100, __("Queued")));
					},
				});
				d.show();
			}, __("ZATCA"));
		}

		const label = frm.doc.status === "Active" ? __("Re-onboard (new OTP)") : __("Connect to ZATCA");
		frm.add_custom_button(label, () => {
			const sandbox = frm.doc.environment === "Sandbox";
			const d = new frappe.ui.Dialog({
				title: __("Connect to ZATCA ({0})", [__(frm.doc.environment)]),
				fields: [
					{
						fieldtype: "HTML",
						options: `<p class="text-muted">${sandbox
							? __("Sandbox uses the fixed OTP 123345.")
							: __("Log in to <b>fatoora.zatca.gov.sa</b> → Onboard New Solution Unit/Device → generate an OTP (valid 1 hour) and paste it here.")}</p>`,
					},
					{ fieldname: "otp", fieldtype: "Data", label: "OTP", reqd: 1, default: sandbox ? "123345" : "" },
				],
				primary_action_label: __("Connect"),
				primary_action(v) {
					d.hide();
					frappe.call({
						method: "neotec_saas.saas_fatoora.onboarding.start",
						args: { device: frm.doc.name, otp: v.otp },
					}).then(() => frappe.show_progress(__("Connecting to ZATCA"), 2, 100, __("Queued")));
				},
			});
			d.show();
		}).addClass("btn-primary");
	},
});
