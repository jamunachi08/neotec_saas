frappe.provide("nsaas_fatoora");

nsaas_fatoora.tax_setup_dialog = function (company, after) {
	const M = "neotec_saas.saas_fatoora.tax_templates.";
	const acc = (role) => ({
		fieldname: role + "_account", fieldtype: "Link", options: "Account",
		label: role === "output" ? __("Output VAT Account (sales)") : __("Input VAT Account (purchases)"),
		description: __("Leave empty to use the existing account or create {0}", [role === "output" ? "Output VAT 15%" : "Input VAT 15%"]),
		get_query: () => ({ filters: { company: d.get_value("company"), is_group: 0, account_type: "Tax" } }),
	});
	const d = new frappe.ui.Dialog({
		title: __("Create KSA Tax Templates"),
		fields: [
			{ fieldname: "company", fieldtype: "Link", options: "Company", label: __("Company"), reqd: 1, default: company,
				onchange: () => suggest() },
			acc("output"), acc("input"),
			{ fieldtype: "Section Break", label: __("Create") },
			{ fieldname: "sales", fieldtype: "Check", default: 1, label: __("Sales Taxes and Charges Templates (15)"),
				description: __("15%, 15% inclusive, zero rated exports, transport, medicines, metals, education, healthcare, military, exempt and out of scope") },
			{ fieldname: "purchase", fieldtype: "Check", default: 1, label: __("Purchase Taxes and Charges Templates (6)"),
				description: __("Input VAT 15%, 15% inclusive, reverse charge for imported services, zero rated, exempt, out of scope") },
			{ fieldname: "item", fieldtype: "Check", default: 1, label: __("Item Tax Templates (9)"),
				description: __("For items always taxed one way: 15%, medicines, metals, military goods, means of transport, exempt, out of scope") },
			{ fieldtype: "Column Break" },
			{ fieldname: "export_rule", fieldtype: "Check", default: 1, label: __("Export tax rule"),
				description: __("Customers with Tax Category 'KSA Export' get the zero-rated export template automatically") },
			{ fieldname: "fill_existing", fieldtype: "Check", default: 1, label: __("Fill ZATCA fields on existing templates"),
				description: __("Templates that already exist with the same name are kept; only empty ZATCA fields are filled") },
		],
		primary_action_label: __("Create"),
		primary_action(v) {
			frappe.call({ method: M + "setup", args: v, freeze: true, freeze_message: __("Creating tax templates") }).then((r) => {
				d.hide();
				show(r.message || {});
				after && after();
			});
		},
	});
	function suggest() {
		const c = d.get_value("company");
		if (!c) return;
		frappe.call({ method: M + "suggest", args: { company: c } }).then((r) => {
			const s = r.message || {};
			if (s.output && !d.get_value("output_account")) d.set_value("output_account", s.output);
			if (s.input && !d.get_value("input_account")) d.set_value("input_account", s.input);
		});
	}
	function show(rep) {
		const link = (dt, n) => `<a href="/app/${frappe.router.slug(dt)}/${encodeURIComponent(n)}">${frappe.utils.escape_html(n)}</a>`;
		const list = (title, rows) => rows && rows.length
			? `<h6 style="margin-top:12px">${title} (${rows.length})</h6><ul>${rows.map((x) => `<li>${link(x.doctype, x.name)} <span class="text-muted">${__(x.doctype)}</span></li>`).join("")}</ul>` : "";
		const accs = (rep.accounts || []).map((a) => `<li>${link("Account", a.account)} — ${a.role === "output" ? __("Output VAT") : __("Input VAT")}${a.created ? " <b>(" + __("created") + ")</b>" : ""}</li>`).join("");
		frappe.msgprint({
			title: __("KSA tax templates"), indicator: "green", wide: true,
			message: `<h6>${__("VAT accounts")}</h6><ul>${accs}</ul>${list(__("Created"), rep.created)}${list(__("Updated (ZATCA fields filled)"), rep.updated)}${list(__("Already there, unchanged"), rep.kept)}`
				+ ((rep.notes || []).length ? `<ul class="text-muted">${rep.notes.map((n) => "<li>" + frappe.utils.escape_html(n) + "</li>").join("")}</ul>` : ""),
		});
	}
	d.show();
	suggest();
};

nsaas_fatoora.show_sync_result = nsaas_fatoora.show_sync_result || function (d) {
	const esc = frappe.utils.escape_html;
	const lines = (d.zatca_messages || "").split("\n").filter(Boolean)
		.map((l) => `<li style="color:${l.startsWith("ERROR") ? "var(--red-600)" : "var(--orange-600)"}">${esc(l)}</li>`).join("");
	frappe.msgprint({
		title: __("ZATCA: {0}", [__(d.status)]),
		indicator: ["Cleared", "Reported"].includes(d.status) ? "green" : d.status === "Rejected" ? "red" : "orange",
		message: `<p>${esc(d.sync_note || "")}</p>${lines ? `<ul>${lines}</ul>` : ""}`,
	});
};

// ---- Check ZATCA on a draft: everything submit would do, nothing saved or sent
nsaas_fatoora.zatca_check = function (frm, quiet) {
	const run = () => frappe.call({
		method: "neotec_saas.saas_fatoora.precheck." + (quiet ? "check_after_save" : "check"),
		args: { doctype: frm.doctype, name: frm.doc.name },
		freeze: !quiet, freeze_message: __("Checking with ZATCA rules"),
	}).then((r) => {
		const res = r.message;
		if (!res) return;
		frm.__zatca_check = res;
		nsaas_fatoora.zatca_check_indicator(frm);
		if (!quiet) nsaas_fatoora.zatca_check_dialog(frm, res);
		else if (res.applies && !res.ready) frappe.show_alert({ message: __("ZATCA check: {0} problem(s). Click 'Check ZATCA' for details.", [res.errors]), indicator: "red" }, 7);
	});
	if (!quiet && frm.is_dirty()) frm.save().then(run); else run();
};

nsaas_fatoora.zatca_check_indicator = function (frm) {
	const res = frm.__zatca_check;
	if (!res || !res.applies || frm.doc.docstatus !== 0) return;
	if (res.ready) frm.dashboard.add_indicator(res.warnings ? __("ZATCA check: ready, {0} warning(s)", [res.warnings]) : __("ZATCA check: ready to submit"), res.warnings ? "orange" : "green");
	else frm.dashboard.add_indicator(__("ZATCA check: {0} problem(s)", [res.errors]), "red");
};

nsaas_fatoora.zatca_check_dialog = function (frm, res) {
	const esc = frappe.utils.escape_html;
	const icon = { ok: "✅", warning: "⚠️", error: "❌", info: "ℹ️" };
	const color = { ok: "var(--green-600)", warning: "var(--orange-600)", error: "var(--red-600)", info: "var(--text-muted)" };
	let html;
	if (!res.applies) {
		html = `<div class="alert alert-info">${esc(res.message || "")}</div>`;
	} else {
		const banner = res.ready
			? `<div style="padding:12px;border-radius:8px;background:var(--green-50);color:var(--green-700);font-weight:600">✅ ${__("Ready to submit")}${res.warnings ? " · " + __("{0} warning(s) to review", [res.warnings]) : ""}</div>`
			: `<div style="padding:12px;border-radius:8px;background:var(--red-50);color:var(--red-700);font-weight:600">❌ ${__("Not ready: fix {0} problem(s) before submitting", [res.errors])}</div>`;
		const order = { error: 0, warning: 1, info: 2, ok: 3 };
		const rows = [...res.items].sort((a, b) => order[a.status] - order[b.status]).map((i) => `<tr>
			<td style="width:28px">${icon[i.status]}</td>
			<td><b style="color:${color[i.status]}">${esc(i.title)}</b>${i.code ? ` <code>${esc(i.code)}</code>` : ""}${i.detail ? `<div class="small">${esc(i.detail)}</div>` : ""}</td></tr>`).join("");
		const s = res.summary || {};
		const money = (v) => format_currency(v, s.currency);
		const sum = s.kind ? `<table class="table table-bordered small" style="margin-top:12px">
			<tr><td>${__("Device")}</td><td>${esc(s.device)} · ${esc(__(s.environment || ""))}</td></tr>
			<tr><td>${__("Sent as")}</td><td>${esc(s.kind)} · ${esc(s.document)} · ${__("type")} ${esc(s.type_code)} · KSA-2 ${esc(s.transaction_code)}</td></tr>
			<tr><td>${__("On submit")}</td><td>${esc(s.on_submit)}</td></tr>
			<tr><td>${__("Totals sent")}</td><td>${__("Taxable")} ${money(s.taxable)} · ${__("VAT")} ${money(s.vat)} · ${__("Total")} ${money(s.total)}${s.prepaid ? " · " + __("Advance") + " " + money(s.prepaid) : ""} · <b>${__("Payable")} ${money(s.payable)}</b></td></tr>
			<tr><td>${__("Invoice counter")}</td><td>${__("Next ICV would be {0}", [s.next_icv])}</td></tr></table>` : "";
		html = banner + `<table class="table" style="margin-top:12px">${rows}</table>` + sum
			+ `<div class="text-muted small">${__("Nothing was saved or sent: this check signs the e-invoice in memory and checks it against ZATCA's business rules. ZATCA itself gives the final answer on submit.")}</div>`;
	}
	const d = new frappe.ui.Dialog({ title: __("ZATCA check: {0}", [frm.doc.name]), size: "large", fields: [{ fieldtype: "HTML", fieldname: "body" }] });
	d.fields_dict.body.$wrapper.html(html);
	if (res.xml) {
		d.set_secondary_action_label(__("Download XML preview"));
		d.set_secondary_action(() => {
			const blob = new Blob([res.xml], { type: "application/xml" });
			const a = document.createElement("a");
			a.href = URL.createObjectURL(blob);
			a.download = `${frm.doc.name}-zatca-preview.xml`;
			a.click();
			URL.revokeObjectURL(a.href);
		});
	}
	d.set_primary_action(__("Check again"), () => { d.hide(); nsaas_fatoora.zatca_check(frm); });
	d.show();
};

nsaas_fatoora.zatca_check_button = function (frm) {
	if (frm.doc.docstatus !== 0 || frm.is_new()) return;
	if (frm.doctype === "Purchase Invoice" && !frm.doc.fatoora_self_billed) return;
	frm.add_custom_button(__("Check ZATCA"), () => nsaas_fatoora.zatca_check(frm), __("ZATCA"));
	nsaas_fatoora.zatca_check_indicator(frm);
};

// Shared by Sales Invoice and POS Invoice forms
(function () {
	const OK = ["Cleared", "Cleared with Warnings", "Reported", "Reported with Warnings", "Phase 1"];
	const handler = {
		setup(frm) {
			frm.set_query("prepayment_invoice", "fatoora_prepayments", () => ({
				filters: { customer: frm.doc.customer, company: frm.doc.company, docstatus: 1, fatoora_is_prepayment: 1, name: ["!=", frm.doc.name] },
			}));
		},
		fatoora_export(frm) {
			if (frm.doc.fatoora_export && (frm.doc.fatoora_invoice_type || "Auto") === "Auto") frm.set_value("fatoora_invoice_type", "Standard");
		},
		after_save(frm) {
			if (frm.doc.docstatus === 0) nsaas_fatoora.zatca_check(frm, true);
		},
		refresh(frm) {
			nsaas_fatoora.zatca_check_button(frm);
			const kinds = [["fatoora_export", __("Export")], ["fatoora_third_party", __("Third party")], ["fatoora_nominal", __("Nominal")],
				["fatoora_summary", __("Summary")], ["fatoora_is_prepayment", __("Advance payment (386)")], ["fatoora_pmm", __("Profit margin - not sent")]]
				.filter(([f]) => frm.doc[f]).map(([, l]) => l);
			if (kinds.length) frm.dashboard.add_indicator(__("ZATCA kind: {0}", [kinds.join(", ")]), "blue");
			const s = frm.doc.fatoora_status;
			if (!s || frm.doc.docstatus !== 1) return;
			frm.dashboard.add_indicator(__("ZATCA: {0}", [__(s)]), OK.includes(s) ? "green" : s === "Rejected" ? "red" : "orange");
			if (!OK.includes(s) && frm.doc.fatoora_invoice) {
				frappe.call({ method: "neotec_saas.saas_fatoora.syncinfo.why", args: { fatoora_invoice: frm.doc.fatoora_invoice } }).then((r) => {
					const w = r.message || {};
					if (w.reason) frm.dashboard.set_headline_alert(`<b>${__("ZATCA: why not synced")}:</b> ${frappe.utils.escape_html(w.reason)}`, s === "Rejected" ? "red" : "orange");
				});
			}
			if (!OK.includes(s)) {
				frm.add_custom_button(__("Resend to ZATCA"), () =>
					frappe.call({
						method: "neotec_saas.saas_fatoora.events.resend_for_invoice",
						args: { doctype: frm.doctype, name: frm.doc.name },
						freeze: true,
					}).then(() => frm.reload_doc()).then(() => frappe.db.get_doc("Fatoora Invoice", frm.doc.fatoora_invoice)).then((d) => nsaas_fatoora.show_sync_result(d)),
					__("ZATCA")
				);
			}
			if (frm.doc.fatoora_invoice && s !== "Phase 1") {
				frm.add_custom_button(__("PDF/A-3 with XML"), () => {
					window.open(`/api/method/neotec_saas.saas_fatoora.pdf.download?doctype=${encodeURIComponent(frm.doctype)}&name=${encodeURIComponent(frm.doc.name)}`);
				}, __("ZATCA"));
			}
			if (frm.doc.fatoora_invoice) {
				frm.add_custom_button(__("ZATCA Log"), () => frappe.set_route("Form", "Fatoora Invoice", frm.doc.fatoora_invoice), __("ZATCA"));
			}
		},
	};
	frappe.ui.form.on("Sales Invoice", Object.assign({}, handler, {
		fatoora_retention_percent(frm) { frm.trigger("fatoora_retention_calc"); },
		fatoora_retention_amount(frm) { if (!frm.doc.fatoora_retention_percent) frm.trigger("fatoora_retention_calc"); },
		fatoora_retention_calc(frm) {
			const total = frm.doc.disable_rounded_total ? frm.doc.grand_total : (frm.doc.rounded_total || frm.doc.grand_total);
			const pct = flt(frm.doc.fatoora_retention_percent);
			const ret = pct ? flt(total * pct / 100, 2) : flt(frm.doc.fatoora_retention_amount);
			if (pct) frm.set_value("fatoora_retention_amount", ret);
			frm.set_value("fatoora_amount_due_now", ret ? flt(total - ret, 2) : 0);
		},
	}));
	frappe.ui.form.on("POS Invoice", handler);
	// self-billed Purchase Invoices: status and ZATCA buttons
	frappe.ui.form.on("Purchase Invoice", {
		after_save(frm) {
			if (frm.doc.docstatus === 0 && frm.doc.fatoora_self_billed) nsaas_fatoora.zatca_check(frm, true);
		},
		refresh(frm) {
			if (frm.doc.fatoora_self_billed) frm.dashboard.add_indicator(__("Self-billed e-invoice"), "blue");
			if (frm.doc.fatoora_self_billed || frm.doc.fatoora_status) handler.refresh.call(this, frm);
		},
	});
})();
