frappe.pages["nsaas-team"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("My Team"), single_column: true });
	const $body = $('<div class="nsaas-team"></div>').appendTo(page.main);
	const M = "neotec_saas.saas_tenant.team.";
	const AR = frappe.boot.lang === "ar";
	const esc = frappe.utils.escape_html;
	const T = (p) => (AR && p.title_ar) || p.title;
	const LIMITS = { Company: "restrict_company", Branch: "restrict_branch", Warehouse: "restrict_warehouse", "Cost Center": "restrict_cost_center", Territory: "restrict_territory", "POS Profile": "restrict_pos_profile" };
	let D = null;

	const pill = (s) => {
		const c = { Active: "green", "Waiting For Seat": "orange", Disabled: "gray" }[s] || "blue";
		return `<span class="indicator-pill ${c}">${__(s)}</span>`;
	};

	function seatsHtml(s) {
		if (!s.max_users) return `<div class="text-muted">${__("No user limit on this site")}</div>`;
		const pct = Math.min(100, Math.round((100 * s.full) / s.max_users));
		const free = s.free_viewer_users ? ` · ${__("View-only users")}: ${s.viewers_free_used}/${s.free_viewer_users} ${__("free")}` : "";
		return `<div style="max-width:520px">
			<div class="flex justify-between"><b>${__("Users")}: ${s.full} / ${s.max_users}</b><span class="text-muted">${s.available > 0 ? __("{0} free", [s.available]) : __("All users in use")}${free}</span></div>
			<div class="progress" style="height:8px;margin:6px 0"><div class="progress-bar ${pct >= 100 ? "bg-danger" : ""}" style="width:${pct}%"></div></div></div>`;
	}

	function render() {
		const s = D.seats;
		const waiting = D.members.filter((m) => m.status === "Waiting For Seat").length;
		const inactive = D.members.filter((m) => m.inactive).length;
		const mods = (D.modules || []).map((m) => `<span class="indicator-pill ${m.source === "Trial" ? "orange" : "blue"}" title="${esc(m.source)}${m.trial_end ? " → " + m.trial_end : ""}">${esc(m.icon || "")} ${esc(AR ? m.title_ar || m.title : m.title)}</span>`).join(" ");
		const rows = D.members.map((m) => {
			const prof = m.profiles.map((p) => { const x = D.profiles.find((y) => y.name === p); return `<span class="indicator-pill blue">${esc(x ? T(x) : p)}</span>`; }).join(" ");
			const lim = m.restrictions.map((r) => `${__(r.allow)}: ${esc(r.for_value)}`).join(", ");
			return `<tr>
				<td><b>${esc(m.full_name || "")}</b>${m.is_owner ? ` <span class="indicator-pill purple">${__("Owner")}</span>` : ""}<div class="text-muted small">${esc(m.email)}</div>${m.job_title ? `<div class="small">${esc(m.job_title)}</div>` : ""}</td>
				<td>${prof}${lim ? `<div class="small text-muted">${lim}</div>` : ""}${m.sod_warning ? `<div class="small text-warning">⚠ ${esc(m.sod_warning)}</div>` : ""}</td>
				<td>${__(m.seat_type || "Full")}${m.valid_till ? `<div class="small text-muted">${__("Until")} ${m.valid_till}</div>` : ""}</td>
				<td>${pill(m.status)}${m.inactive ? `<div class="small text-warning">${__("Inactive {0}+ days", [D.inactive_days])}</div>` : ""}</td>
				<td class="small">${m.last_login ? frappe.datetime.comment_when(m.last_login) : "-"}</td>
				<td style="white-space:nowrap"><button class="btn btn-xs btn-default" data-edit="${esc(m.email)}">${__("Edit")}</button>
					${m.is_owner ? "" : `<button class="btn btn-xs btn-default" data-en="${esc(m.email)}" data-v="${m.enabled ? 0 : 1}">${m.enabled ? __("Disable") : __("Enable")}</button>`}</td></tr>`;
		}).join("");
		$body.html(`
			<div class="frappe-card" style="padding:16px;margin-bottom:12px">
				${seatsHtml(s)}
				<div style="margin-top:8px">${D.buy_url ? `<a class="btn btn-sm btn-primary" href="${esc(D.buy_url)}" target="_blank">＋ ${__("Buy more users")}</a>` : ""}
				${D.seat_price ? `<span class="text-muted small" style="margin-inline-start:8px">${__("{0} per user per month", [format_currency(D.seat_price, "SAR")])}</span>` : ""}</div>
				${waiting ? `<div class="alert alert-warning" style="margin-top:10px">${__("{0} users are waiting for a free seat. They are activated automatically when you buy more users.", [waiting])}</div>` : ""}
				${inactive ? `<div class="text-muted small" style="margin-top:6px">${__("{0} users have not logged in for {1} days. Disable them to free their seats.", [inactive, D.inactive_days])}</div>` : ""}
				${mods ? `<div style="margin-top:10px"><span class="text-muted small">${__("Modules on your plan")}:</span> ${mods}</div>` : ""}
			</div>
			<table class="table table-bordered frappe-card"><thead><tr>
				<th>${__("User")}</th><th>${__("Access")}</th><th>${__("Seat")}</th><th>${__("Status")}</th><th>${__("Last Login")}</th><th></th>
			</tr></thead><tbody>${rows}</tbody></table>`);
		$body.find("[data-edit]").on("click", function () { memberDialog(D.members.find((m) => m.email === $(this).data("edit"))); });
		$body.find("[data-en]").on("click", function () {
			frappe.call({ method: M + "set_enabled", args: { email: $(this).data("en"), enabled: $(this).data("v") } }).then(load);
		});
	}

	function memberDialog(m) {
		m = m || { profiles: [], restrictions: [], language: AR ? "ar" : "en" };
		const profOpts = D.profiles.map((p) => ({ label: `${p.icon || ""} ${T(p)}${p.view_only ? " (" + __("view-only") + ")" : ""}`, value: p.name, checked: m.profiles.includes(p.name) }));
		const limitFields = Object.keys(LIMITS).filter((k) => (D.options[k] || []).length).map((k) => ({
			fieldname: "lim_" + frappe.scrub(k), fieldtype: "MultiSelectList", label: __(k),
			get_data: () => (D.options[k] || []).map((v) => ({ value: v, description: "" })),
			default: m.restrictions.filter((r) => r.allow === k).map((r) => r.for_value), hidden: 1,
		}));
		const d = new frappe.ui.Dialog({
			title: m.email ? __("Edit User") : __("Add User"),
			size: "large",
			fields: [
				{ fieldname: "first_name", fieldtype: "Data", label: __("First Name"), reqd: 1, default: m.first_name },
				{ fieldname: "last_name", fieldtype: "Data", label: __("Last Name"), default: m.last_name },
				{ fieldname: "email", fieldtype: "Data", options: "Email", label: __("Email"), reqd: 1, default: m.email, read_only: m.email ? 1 : 0 },
				{ fieldtype: "Column Break" },
				{ fieldname: "mobile", fieldtype: "Data", options: "Phone", label: __("Mobile"), default: m.mobile },
				{ fieldname: "language", fieldtype: "Select", options: [{ value: "ar", label: "العربية" }, { value: "en", label: "English" }], label: __("Language"), default: m.language },
				{ fieldname: "job_title", fieldtype: "Data", label: __("Job Title"), default: m.job_title },
				{ fieldtype: "Section Break", label: __("Access") },
				...(D.ai ? [
					{ fieldname: "job", fieldtype: "Small Text", label: __("Describe the job (optional)"), description: __("e.g. cashier at the Olaya branch, or accountant who approves payments") },
					{ fieldname: "ai_btn", fieldtype: "Button", label: __("✨ Suggest access") },
				] : []),
				{ fieldname: "profiles", fieldtype: "MultiCheck", label: __("Access Profiles"), options: profOpts, columns: 2, reqd: 1 },
				{ fieldname: "lim_help", fieldtype: "HTML" },
				...limitFields,
				{ fieldtype: "Section Break", label: __("More"), collapsible: 1 },
				{ fieldname: "department", fieldtype: "Data", label: __("Department"), default: m.department },
				{ fieldname: "valid_till", fieldtype: "Date", label: __("Access Ends On"), default: m.valid_till, description: __("For temporary staff, auditors or consultants") },
				{ fieldtype: "Column Break" },
				{ fieldname: "login_after", fieldtype: "Int", label: __("Login Allowed From Hour (0-23)"), default: m.login_after },
				{ fieldname: "login_before", fieldtype: "Int", label: __("Login Allowed Until Hour (0-23)"), default: m.login_before },
				{ fieldname: "restrict_ip", fieldtype: "Small Text", label: __("Login Only From IP Addresses"), default: m.restrict_ip },
			],
			primary_action_label: m.email ? __("Save") : __("Add User"),
			primary_action(v) {
				const restrictions = [];
				Object.keys(LIMITS).forEach((k) => {
					const f = d.fields_dict["lim_" + frappe.scrub(k)];
					if (f && !f.df.hidden) (v["lim_" + frappe.scrub(k)] || []).forEach((x, i) => restrictions.push({ allow: k, for_value: x, is_default: i === 0 ? 1 : 0 }));
				});
				const data = { ...v, profiles: v.profiles || [], restrictions };
				Object.keys(data).forEach((k) => k.startsWith("lim_") && delete data[k]);
				delete data.job; delete data.ai_btn; delete data.lim_help;
				frappe.call({ method: M + "save_member", args: { data: JSON.stringify(data) }, freeze: true }).then((r) => {
					d.hide();
					const x = r.message || {};
					if (x.status === "Waiting For Seat") frappe.msgprint({ title: __("Waiting for a seat"), indicator: "orange", message: __("All users of your plan are in use. This user is saved and will be activated automatically when you buy more users.") + (D.buy_url ? `<br><br><a class="btn btn-primary btn-sm" target="_blank" href="${esc(D.buy_url)}">${__("Buy more users")}</a>` : "") });
					else frappe.show_alert({ message: x.status === "Active" ? __("User is active") : __(x.status || "Saved"), indicator: "green" });
					if (x.sod_warning) frappe.msgprint({ title: __("Check this access"), indicator: "orange", message: esc(x.sod_warning) });
					load();
				});
			},
		});
		const syncLimits = () => {
			const chosen = d.get_value("profiles") || [];
			const ps = D.profiles.filter((p) => chosen.includes(p.name));
			let any = false;
			Object.entries(LIMITS).forEach(([k, flag]) => {
				const f = d.fields_dict["lim_" + frappe.scrub(k)];
				if (!f) return;
				const show = ps.some((p) => p[flag]);
				any = any || show;
				d.set_df_property(f.df.fieldname, "hidden", show ? 0 : 1);
			});
			d.fields_dict.lim_help.$wrapper.html(any ? `<div class="text-muted small">${__("Optional: limit this user to specific branches, warehouses or POS profiles. Leave empty for all.")}</div>` : "");
		};
		d.$wrapper.on("change", "[data-fieldname=profiles] input", syncLimits);
		if (d.fields_dict.ai_btn) d.fields_dict.ai_btn.$input.on("click", () => {
			const job = d.get_value("job");
			if (!job) return frappe.show_alert({ message: __("Describe the job first"), indicator: "orange" });
			frappe.call({ method: M + "suggest_access", args: { job_description: job }, freeze: true, freeze_message: __("Thinking…") }).then((r) => {
				const x = r.message || {};
				d.fields_dict.profiles.$wrapper.find("input[type=checkbox]").each(function () { $(this).prop("checked", (x.profiles || []).includes($(this).attr("data-unit"))); });
				syncLimits();
				frappe.show_alert({ message: (x.reason || __("Suggestion applied. Review it before saving.")), indicator: "blue" }, 8);
			});
		});
		d.show();
		syncLimits();
	}

	function profileDialog() {
		frappe.call(M + "assignable_roles").then((r) => {
			const d = new frappe.ui.Dialog({
				title: __("New Access Profile"),
				fields: [
					{ fieldname: "title", fieldtype: "Data", label: __("Title"), reqd: 1 },
					{ fieldname: "title_ar", fieldtype: "Data", label: __("Title (Arabic)") },
					{ fieldname: "roles", fieldtype: "MultiCheck", label: __("Roles"), columns: 2, reqd: 1, options: (r.message || []).map((x) => ({ label: __(x), value: x })) },
					{ fieldname: "limit_by", fieldtype: "MultiCheck", label: __("Allow limiting by"), columns: 3, options: Object.keys(LIMITS).map((k) => ({ label: __(k), value: k })) },
				],
				primary_action_label: __("Create"),
				primary_action(v) {
					frappe.call({ method: M + "save_profile", args: { data: JSON.stringify(v) } }).then(() => { d.hide(); load(); });
				},
			});
			d.show();
		});
	}

	page.set_primary_action(__("Add User"), () => memberDialog(), "add");
	page.add_menu_item(__("New Access Profile"), profileDialog);
	page.add_menu_item(__("Import Users From Excel"), () => frappe.new_doc("Data Import", { reference_doctype: "SaaS Team Member", import_type: "Insert New Records" }));
	page.add_menu_item(__("Access Profiles"), () => frappe.set_route("List", "SaaS Access Profile"));

	function load() {
		frappe.call(M + "overview").then((r) => { D = r.message; render(); });
	}
	load();
};
