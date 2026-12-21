frappe.pages["zatca-monitor"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("ZATCA Monitor"), single_column: true });
	const M = "neotec_saas.saas_fatoora.monitor.";
	const esc = frappe.utils.escape_html;
	const can_manage = frappe.user.has_role(["System Manager", "Fatoora Manager"]);
	const $b = $(`<div class="zm"></div>`).appendTo(page.main);
	$(`<style>
		.zm { padding-bottom: 40px; }
		.zm .zm-kpis { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 10px; margin: 10px 0 16px; }
		.zm .zm-kpi { background: var(--card-bg); border: 1px solid var(--border-color); border-radius: 10px; padding: 12px 14px; cursor: default; }
		.zm .zm-kpi[data-go] { cursor: pointer; } .zm .zm-kpi[data-go]:hover { border-color: var(--primary); }
		.zm .zm-kpi .v { font-size: 22px; font-weight: 700; line-height: 1.2; } .zm .zm-kpi .l { color: var(--text-muted); font-size: 12px; }
		.zm .zm-kpi.red .v { color: var(--red-500); } .zm .zm-kpi.orange .v { color: var(--orange-500); } .zm .zm-kpi.green .v { color: var(--green-600); }
		.zm .zm-sec { background: var(--card-bg); border: 1px solid var(--border-color); border-radius: 10px; padding: 14px 16px; margin-bottom: 14px; }
		.zm .zm-sec h5 { margin: 0 0 10px; font-weight: 700; display: flex; justify-content: space-between; align-items: center; gap: 8px; }
		.zm table { width: 100%; font-size: 12.5px; } .zm th { color: var(--text-muted); font-weight: 600; }
		.zm td, .zm th { padding: 6px 8px; border-bottom: 1px solid var(--border-color); vertical-align: top; }
		.zm .zm-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 12px; }
		.zm .zm-dev { border: 1px solid var(--border-color); border-radius: 10px; padding: 12px; }
		.zm .zm-dev.Critical { border-color: var(--red-400); } .zm .zm-dev.Attention { border-color: var(--orange-400); }
		.zm .zm-dev dl { display: grid; grid-template-columns: auto 1fr; gap: 2px 10px; margin: 8px 0 0; font-size: 12px; }
		.zm .zm-dev dt { color: var(--text-muted); font-weight: 400; } .zm .zm-dev dd { margin: 0; }
		.zm .zm-two { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; } @media (max-width: 900px) { .zm .zm-two { grid-template-columns: 1fr; } }
		.zm .zm-empty { color: var(--text-muted); font-size: 12.5px; padding: 6px 0; }
		.zm .zm-banner { border-radius: 10px; padding: 10px 14px; margin-bottom: 10px; }
		.zm .zm-banner.red { background: var(--red-50); color: var(--red-700); } .zm .zm-banner.orange { background: var(--orange-50); color: var(--orange-700); }
		.zm .num { text-align: end; white-space: nowrap; } .zm .muted { color: var(--text-muted); }
	</style>`).appendTo(wrapper);

	const f = {
		company: page.add_field({ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", change: () => load() }),
		from_date: page.add_field({ fieldname: "from_date", label: __("From"), fieldtype: "Date", default: frappe.datetime.add_days(frappe.datetime.get_today(), -29), change: () => load() }),
		to_date: page.add_field({ fieldname: "to_date", label: __("To"), fieldtype: "Date", default: frappe.datetime.get_today(), change: () => load() }),
		auto: page.add_field({ fieldname: "auto", label: __("Refresh every minute"), fieldtype: "Check", default: 1 }),
	};
	page.set_primary_action(__("Refresh"), () => load(), "refresh");
	if (can_manage) {
		page.add_inner_button(__("Resend all waiting"), () =>
			frappe.confirm(__("Send every Pending and Failed invoice to ZATCA again, oldest first?"), () => resend(["__all_open__"]))
		);
		page.add_inner_button(__("Run health check"), () =>
			frappe.call({ method: M + "health_check", args: { notify: 0 }, freeze: true, freeze_message: __("Checking invoice chain and devices…") }).then(load)
		);
	}
	page.add_menu_item(__("Fatoora Settings"), () => frappe.set_route("Form", "Fatoora Settings"));
	page.add_menu_item(__("API Log"), () => frappe.set_route("List", "Fatoora API Log"));
	page.add_menu_item(__("ZATCA Compliance Audit"), () => frappe.set_route("query-report", "ZATCA Compliance Audit"));
	page.add_menu_item(__("ZATCA VAT Reconciliation"), () => frappe.set_route("query-report", "ZATCA VAT Reconciliation"));
	page.add_menu_item(__("ZATCA Error Analysis"), () => frappe.set_route("query-report", "ZATCA Error Analysis"));
	page.add_menu_item(__("ZATCA Missing Invoices"), () => frappe.set_route("query-report", "ZATCA Missing Invoices"));

	let D = null, chart = null;
	const money = (v) => format_currency(v || 0, frappe.defaults.get_default("currency") || "SAR");
	const when = (v) => (v ? frappe.datetime.comment_when(v) : "-");
	const inv = (dt, n) => (n ? `<a href="/app/${frappe.router.slug(dt || "Sales Invoice")}/${encodeURIComponent(n)}">${esc(n)}</a>` : "");
	const rec = (n) => `<a class="muted" href="/app/fatoora-invoice/${encodeURIComponent(n)}">${esc(n)}</a>`;
	const pill = (s) => {
		const c = { Cleared: "green", Reported: "green", "Cleared with Warnings": "yellow", "Reported with Warnings": "yellow", Rejected: "red", Failed: "red", Pending: "orange", "Phase 1": "blue" }[s] || "gray";
		return `<span class="indicator-pill ${c}">${__(s)}</span>`;
	};
	const empty = (t) => `<div class="zm-empty">${t}</div>`;

	function resend(names) {
		frappe.call({ method: M + "resend", args: { names: JSON.stringify(names) }, freeze: true, freeze_message: __("Sending to ZATCA…") }).then((r) => {
			const x = r.message || {};
			frappe.show_alert({ message: Object.entries(x).map(([k, v]) => `${__(k)}: ${v}`).join(" · ") || __("Nothing to send"), indicator: "blue" }, 8);
			load();
		});
	}

	function kpis() {
		const k = D.kpis;
		const overdue = D.deadline.filter((r) => r.hours_left < 0).length;
		const waiting = k.pending + k.failed;
		const card = (v, l, cls = "", go = "") => `<div class="zm-kpi ${cls}" ${go ? `data-go="${go}"` : ""}><div class="v">${v}</div><div class="l">${l}</div></div>`;
		return `<div class="zm-kpis">
			${card(k.total, __("ZATCA records"))}
			${card(k.acceptance_rate === null ? "-" : k.acceptance_rate + "%", __("Accepted by ZATCA"), k.acceptance_rate === null ? "" : k.acceptance_rate >= 99 ? "green" : k.acceptance_rate >= 95 ? "orange" : "red")}
			${card(k.cleared, __("Cleared (B2B)"), "", "Cleared")}
			${card(k.reported, __("Reported (B2C)"), "", "Reported")}
			${card(k.warnings, __("Accepted with warnings"), k.warnings ? "orange" : "", "Cleared with Warnings")}
			${card(k.rejected, __("Rejected"), k.rejected ? "red" : "", "Rejected")}
			${card(waiting, __("Waiting to send"), waiting ? "orange" : "", "Pending")}
			${card(overdue, __("Past 24-hour deadline"), overdue ? "red" : "green")}
			${card(D.missing_count, __("Invoices with no ZATCA record"), D.missing_count ? "red" : "green")}
			${card(money(k.vat_accepted), __("VAT accepted by ZATCA"))}
			${k.phase1 ? card(k.phase1, __("Phase 1 (QR only)")) : ""}
		</div>`;
	}

	function banners() {
		let h = "";
		if (!D.enabled) h += `<div class="zm-banner orange">⏸ ${__("Sending to ZATCA is paused in Fatoora Settings. Invoices are signed and wait as Pending.")}</div>`;
		if ((D.health.other_apps || []).length) h += `<div class="zm-banner orange">⚠ ${__("Another ZATCA app is installed on this site: {0}. Make sure only one app sends each company's invoices to ZATCA.", [esc(D.health.other_apps.join(", "))])}</div>`;
		if (D.health.status === "Critical") h += `<div class="zm-banner red">⛔ ${__("Health check found critical problems. See the devices below.")}</div>`;
		return h;
	}

	function deadlineSec() {
		const rows = D.deadline;
		const body = rows.length ? `<table><thead><tr>${can_manage ? `<th><input type="checkbox" class="zm-all"></th>` : ""}<th>${__("Invoice")}</th><th>${__("Company")}</th><th>${__("Status")}</th><th class="num">${__("Hours left")}</th><th class="num">${__("Attempts")}</th><th>${__("Last message")}</th></tr></thead><tbody>
			${rows.map((r) => `<tr>${can_manage ? `<td><input type="checkbox" class="zm-sel" value="${esc(r.name)}"></td>` : ""}<td>${inv(r.reference_doctype, r.reference_name)}<br>${rec(r.name)}</td><td>${esc(r.company)}</td><td>${pill(r.status)}</td>
				<td class="num" style="font-weight:700;color:${r.hours_left < 0 ? "var(--red-500)" : r.hours_left < 6 ? "var(--orange-500)" : "inherit"}">${r.hours_left < 0 ? __("{0} h late", [Math.abs(r.hours_left)]) : r.hours_left}</td>
				<td class="num">${r.attempts || 0}</td><td class="muted">${esc((r.last_message || "").slice(0, 160))}</td></tr>`).join("")}</tbody></table>`
			: empty("✅ " + __("Every simplified invoice has been reported."));
		return `<div class="zm-sec"><h5><span>⏱ ${__("B2C 24-hour reporting deadline")}</span>${can_manage && rows.length ? `<button class="btn btn-xs btn-primary zm-resend-sel">${__("Resend selected")}</button>` : ""}</h5>${body}</div>`;
	}

	function b2bSec() {
		const rows = D.b2b_open;
		return `<div class="zm-sec"><h5>🏢 ${__("B2B invoices not cleared")}</h5>${rows.length ? `<table><thead><tr><th>${__("Invoice")}</th><th>${__("Company")}</th><th>${__("Status")}</th><th>${__("Since")}</th><th>${__("Last message")}</th></tr></thead><tbody>
			${rows.map((r) => `<tr><td>${inv(r.reference_doctype, r.reference_name)}<br>${rec(r.name)}</td><td>${esc(r.company)}</td><td>${pill(r.status)}</td><td>${when(r.creation)}</td><td class="muted">${esc((r.last_message || "").slice(0, 160))}</td></tr>`).join("")}</tbody></table>`
			: empty("✅ " + __("Every standard invoice is cleared."))}</div>`;
	}

	function devicesSec() {
		const d = D.devices;
		if (!d.length) return `<div class="zm-sec"><h5>📟 ${__("Devices (EGS units)")}</h5>${empty(__("No ZATCA device yet. Create a Fatoora Device for each company or branch."))}</div>`;
		return `<div class="zm-sec"><h5>📟 ${__("Devices (EGS units)")} <span class="muted small">${__("Health checked")}: ${when(D.health.checked)}</span></h5><div class="zm-grid">${d.map((x) => {
			const lvl = x.level || "";
			const cert = x.cert_days === null || x.cert_days === undefined ? "-" : x.cert_days < 0 ? `<b style="color:var(--red-500)">${__("Expired")}</b>` : `${x.cert_days} ${__("days")}`;
			return `<div class="zm-dev ${lvl}"><div class="flex justify-between"><a href="/app/fatoora-device/${encodeURIComponent(x.name)}"><b>${esc(x.device_name || x.name)}</b></a>${lvl ? `<span class="indicator-pill ${{ Healthy: "green", Attention: "orange", Critical: "red" }[lvl]}">${__(lvl)}</span>` : ""}</div>
				<div class="muted small">${esc(x.company)}${x.pos_profile ? " · " + esc(x.pos_profile) : ""}</div>
				<dl><dt>${__("Status")}</dt><dd>${__(x.status)} · ${__(x.environment)}</dd>
				<dt>${__("Phase")}</dt><dd>${__(x.phase)}</dd>
				<dt>${__("Invoice counter (ICV)")}</dt><dd>${x.icv || 0}</dd>
				<dt>${__("Certificate")}</dt><dd>${cert}</dd>
				<dt>${__("Last accepted")}</dt><dd>${when(x.last_success)}</dd>
				<dt>${__("Last failure")}</dt><dd>${when(x.last_failure)}</dd>
				<dt>${__("Waiting")}</dt><dd>${x.queue}${x.rejected_7d ? ` · <span style="color:var(--red-500)">${__("{0} rejected in 7 days", [x.rejected_7d])}</span>` : ""}</dd>
				<dt>${__("Today")}</dt><dd>${x.today}</dd></dl>
				${(x.issues || []).length ? `<ul class="small" style="margin:8px 0 0;padding-inline-start:18px">${x.issues.map((i) => `<li>${esc(i)}</li>`).join("")}</ul>` : ""}</div>`;
		}).join("")}</div></div>`;
	}

	function errorsSec() {
		const e = D.errors;
		return `<div class="zm-sec"><h5>🧯 ${__("Top errors and warnings")}</h5>${e.length ? `<table><thead><tr><th>${__("Type")}</th><th>${__("Code")}</th><th>${__("Message")}</th><th class="num">${__("Count")}</th><th>${__("Latest")}</th></tr></thead><tbody>
			${e.map((r) => `<tr><td>${r.type === "Error" ? `<span class="indicator-pill red">${__("Error")}</span>` : `<span class="indicator-pill yellow">${__("Warning")}</span>`}</td><td><code>${esc(r.code || "")}</code></td><td>${esc(r.message)}</td><td class="num">${r.count}</td><td>${rec(r.record)}</td></tr>`).join("")}</tbody></table>`
			: empty("✅ " + __("No errors or warnings in this period."))}</div>`;
	}

	function reconSec() {
		const r = D.reconciliation;
		return `<div class="zm-sec"><h5>⚖ ${__("VAT: ERPNext vs ZATCA")}</h5><table><thead><tr><th>${__("Company")}</th><th class="num">${__("Invoices")}</th><th class="num">${__("VAT in ERPNext")}</th><th class="num">${__("Accepted")}</th><th class="num">${__("Waiting")}</th><th class="num">${__("Rejected")}</th><th class="num">${__("Phase 1")}</th><th class="num">${__("Difference")}</th></tr></thead><tbody>
			${r.map((x) => `<tr><td>${esc(x.company)}</td><td class="num">${x.erp_invoices} / ${x.zatca_records}</td><td class="num">${money(x.erp_vat)}</td><td class="num">${money(x.vat_accepted)}</td><td class="num">${money(x.vat_pending)}</td><td class="num">${money(x.vat_rejected)}</td><td class="num">${money(x.vat_phase1)}</td>
				<td class="num" style="font-weight:700;color:${Math.abs(x.difference) > 0.05 ? "var(--red-500)" : "var(--green-600)"}">${money(x.difference)}</td></tr>`).join("")}</tbody></table>
			<div class="muted small" style="margin-top:6px">${__("Difference = VAT on submitted invoices in ERPNext minus VAT accepted, waiting or Phase 1. Rejected invoices and invoices with no ZATCA record show up here.")}</div></div>`;
	}

	function missingSec() {
		const m = D.missing, c = D.cancelled;
		return `<div class="zm-two"><div class="zm-sec"><h5>🕳 ${__("Submitted invoices with no ZATCA record")} <span class="muted">${D.missing_count}</span></h5>${m.length ? `<table><thead><tr><th>${__("Invoice")}</th><th>${__("Date")}</th><th>${__("Customer")}</th><th class="num">${__("Total")}</th></tr></thead><tbody>
			${m.map((r) => `<tr><td>${inv(r.doctype, r.name)}</td><td>${frappe.datetime.str_to_user(r.posting_date)}</td><td>${esc(r.customer || "")}</td><td class="num">${money(r.grand_total)}</td></tr>`).join("")}</tbody></table>
			<div class="muted small">${__("Usually: no device for the company or POS profile, or the device was not connected when the invoice was submitted.")}</div>`
			: empty("✅ " + __("Every submitted invoice has a ZATCA record."))}</div>
			<div class="zm-sec"><h5>🚫 ${__("Signed, then cancelled in ERPNext")}</h5>${c.length ? `<table><thead><tr><th>${__("Invoice")}</th><th>${__("ZATCA status")}</th></tr></thead><tbody>
			${c.map((r) => `<tr><td>${inv(r.reference_doctype, r.reference_name)}<br>${rec(r.name)}</td><td>${pill(r.status)}</td></tr>`).join("")}</tbody></table>
			<div class="muted small">${__("These invoices are in the ZATCA chain. If they reached ZATCA, issue a credit note.")}</div>` : empty("✅ " + __("None."))}</div></div>`;
	}

	function qualitySec() {
		const v = D.vat_diff || [], dup = D.duplicates || [];
		const kinds = Object.entries(D.kinds || {}).filter(([k]) => k.trim()).map(([k, n]) => `<span class="indicator-pill gray">${esc(k)}: ${n}</span>`).join(" ");
		return `<div class="zm-sec"><h5>🔎 ${__("Data quality")}</h5>
			${kinds ? `<div class="small" style="margin-bottom:8px">${__("Invoice kinds (type and KSA-2 code)")}: ${kinds}</div>` : ""}
			<div class="small muted" style="margin-bottom:6px">${__("Invoices with local validation warnings")}: ${D.local_warnings || 0}</div>
			${dup.length ? `<div class="zm-banner red">${__("Duplicate UUIDs")}: ${dup.map((d) => esc(d.uuid) + " (" + esc(d.names) + ")").join(", ")}</div>` : ""}
			${v.length ? `<table><thead><tr><th>${__("Invoice")}</th><th class="num">${__("VAT in ERPNext - VAT to ZATCA")}</th><th>${__("Status")}</th></tr></thead><tbody>
				${v.map((r) => `<tr><td>${inv(r.reference_doctype, r.reference_name)}<br>${rec(r.name)}</td><td class="num" style="color:var(--red-500)">${money(r.vat_difference)}</td><td>${pill(r.status)}</td></tr>`).join("")}</tbody></table>
				<div class="muted small">${__("The printed VAT differs from the VAT on the e-invoice. Usually row-wise tax rounding or a tax row that is not a VAT account.")}</div>`
			: empty("✅ " + __("Printed VAT matches the e-invoice VAT on every invoice."))}</div>`;
	}

	function taxSec() {
		const t = D.tax_setup || [];
		const slug = (dt) => frappe.router.slug(dt);
		return `<div class="zm-sec"><h5>🧾 ${__("Tax templates")}</h5>${t.length ? `<table><thead><tr><th>${__("Company")}</th><th>${__("Template")}</th><th>${__("Level")}</th><th>${__("Problem")}</th></tr></thead><tbody>
			${t.map((x) => `<tr><td>${esc(x.company)}</td><td>${x.template ? `<a href="/app/${slug(x.doctype)}/${encodeURIComponent(x.template)}">${esc(x.template)}</a><div class="muted small">${__(x.doctype)}</div>` : `<a href="/app/fatoora-settings">${__("Fatoora Settings")}</a>`}</td>
				<td>${x.level === "error" ? `<span class="indicator-pill red">${__("Error")}</span>` : `<span class="indicator-pill yellow">${__("Warning")}</span>`}</td><td>${esc(x.message)}</td></tr>`).join("")}</tbody></table>`
			: empty("✅ " + __("Tax templates are set up correctly for ZATCA."))}</div>`;
	}

	function apiSec() {
		const a = D.api;
		const ops = Object.entries(a.by_operation || {}).map(([k, v]) => `${__(k)}: ${v}`).join(" · ");
		return `<div class="zm-sec"><h5>🔌 ${__("ZATCA API, last 24 hours")}</h5><div class="zm-kpis" style="margin:0">
			<div class="zm-kpi"><div class="v">${a.calls}</div><div class="l">${__("Calls")}</div></div>
			<div class="zm-kpi ${a.failures ? "red" : "green"}"><div class="v">${a.failures}</div><div class="l">${__("Failed calls")}</div></div>
			<div class="zm-kpi ${a.network_errors ? "red" : ""}"><div class="v">${a.network_errors}</div><div class="l">${__("Network errors")}</div></div>
			<div class="zm-kpi"><div class="v">${a.avg_ms} ms</div><div class="l">${__("Average response")}</div></div>
			<div class="zm-kpi ${a.slow ? "orange" : ""}"><div class="v">${a.p95_ms} ms</div><div class="l">${__("95% of calls faster than")}</div></div>
			<div class="zm-kpi"><div class="v" style="font-size:15px">${when(a.last_call)}</div><div class="l">${__("Last call")}</div></div></div>
			${ops ? `<div class="muted small" style="margin-top:8px">${ops}</div>` : ""}
			${a.last_failure ? `<div class="small" style="margin-top:6px">${__("Last failure")}: ${esc(a.last_failure.operation)} · ${esc(a.last_failure.result)} · HTTP ${esc(a.last_failure.http_status)} · ${when(a.last_failure.timestamp)}${a.last_failure.network_error && a.last_failure.network_error !== "None" ? " · " + esc(a.last_failure.network_error) : ""}</div>` : ""}</div>`;
	}

	function recentSec() {
		return `<div class="zm-sec"><h5>🕘 ${__("Latest activity")}</h5><table><thead><tr><th>${__("Invoice")}</th><th>${__("Status")}</th><th>${__("Kind")}</th><th class="num">${__("Total")}</th><th class="num">${__("VAT")}</th><th class="num">ms</th><th>${__("Updated")}</th></tr></thead><tbody>
			${D.recent.map((r) => `<tr><td>${inv(r.reference_doctype, r.reference_name)}<br>${rec(r.name)}</td><td>${pill(r.status)}</td><td>${__(r.invoice_kind || "")} ${r.invoice_subtype && r.invoice_subtype !== "Invoice" ? "· " + __(r.invoice_subtype) : ""}</td><td class="num">${money(r.grand_total)}</td><td class="num">${money(r.vat_total)}</td><td class="num">${r.response_ms || ""}</td><td>${when(r.modified)}</td></tr>`).join("")}</tbody></table></div>`;
	}

	function render() {
		$b.html(`${banners()}${kpis()}<div class="zm-sec"><h5>📈 ${__("Invoices per day")}</h5><div class="zm-chart"></div></div>
			${deadlineSec()}${b2bSec()}${devicesSec()}${errorsSec()}${reconSec()}${qualitySec()}${taxSec()}${missingSec()}${apiSec()}${recentSec()}`);
		const t = D.trend;
		if (t.labels.length) {
			chart = new frappe.Chart($b.find(".zm-chart")[0], {
				type: "bar", height: 220, barOptions: { stacked: 1, spaceRatio: 0.3 },
				data: {
					labels: t.labels.map((d) => frappe.datetime.str_to_user(d).slice(0, 5)),
					datasets: [
						{ name: __("Accepted"), values: t.accepted }, { name: __("With warnings"), values: t.warnings },
						{ name: __("Rejected"), values: t.rejected }, { name: __("Waiting"), values: t.open },
					],
				},
				colors: ["#16a34a", "#eab308", "#dc2626", "#f97316"],
			});
		}
		$b.find("[data-go]").on("click", function () {
			frappe.route_options = { status: $(this).data("go"), ...(f.company.get_value() ? { company: f.company.get_value() } : {}) };
			frappe.set_route("List", "Fatoora Invoice");
		});
		$b.find(".zm-all").on("change", function () { $b.find(".zm-sel").prop("checked", this.checked); });
		$b.find(".zm-resend-sel").on("click", () => {
			const names = $b.find(".zm-sel:checked").map((i, el) => el.value).get();
			if (!names.length) return frappe.show_alert(__("Select invoices first"));
			resend(names);
		});
	}

	function load() {
		frappe.call({
			method: M + "overview",
			args: { company: f.company.get_value(), from_date: f.from_date.get_value(), to_date: f.to_date.get_value() },
		}).then((r) => { D = r.message; render(); });
	}

	load();
	setInterval(() => { if (f.auto.get_value() && frappe.get_route_str() === "zatca-monitor" && !document.hidden) load(); }, 60000);
};
