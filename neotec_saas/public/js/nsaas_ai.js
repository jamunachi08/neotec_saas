// Neotec AI in the desk: Copilot panel (Ctrl+Shift+A), AI actions on every form, supplier-invoice scanner.
(function () {
	const esc = (s) => frappe.utils.escape_html(String(s == null ? "" : s));
	const md = (s) => {
		const lines = esc(s).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").split("\n");
		let html = "", inList = false;
		lines.forEach((l) => {
			const m = l.match(/^\s*(?:[-•*]|\d+\.)\s+(.*)/);
			if (m) { if (!inList) { html += "<ul>"; inList = true; } html += `<li>${m[1]}</li>`; }
			else { if (inList) { html += "</ul>"; inList = false; } html += l.trim() ? `<p>${l}</p>` : ""; }
		});
		return html + (inList ? "</ul>" : "");
	};

	const CSS = `
	.nai-fab{position:fixed;bottom:22px;inset-inline-end:22px;z-index:1030;width:52px;height:52px;border-radius:50%;border:0;
		background:var(--primary,#0f766e);color:#fff;font-size:22px;box-shadow:0 6px 20px rgba(0,0,0,.18);cursor:pointer}
	.nai-panel{position:fixed;top:60px;bottom:16px;inset-inline-end:16px;width:min(420px,calc(100vw - 32px));z-index:1031;display:none;
		flex-direction:column;background:var(--card-bg,#fff);border:1px solid var(--border-color,#e2e8f0);border-radius:14px;box-shadow:0 12px 40px rgba(0,0,0,.18)}
	.nai-panel.on{display:flex}
	.nai-head{display:flex;align-items:center;gap:8px;padding:10px 12px;border-bottom:1px solid var(--border-color,#e2e8f0)}
	.nai-head select{flex:1}
	.nai-body{flex:1;overflow:auto;padding:12px;display:flex;flex-direction:column;gap:10px}
	.nai-msg{padding:9px 12px;border-radius:12px;max-width:92%;font-size:13px;line-height:1.55}
	.nai-msg p{margin:0 0 4px}.nai-msg ul{margin:4px 0;padding-inline-start:18px}
	.nai-u{align-self:flex-end;background:var(--primary,#0f766e);color:#fff}
	.nai-a{align-self:flex-start;background:var(--control-bg,#f1f5f9)}
	.nai-chips{display:flex;flex-wrap:wrap;gap:6px}
	.nai-chip{border:1px solid var(--border-color,#e2e8f0);border-radius:999px;padding:4px 10px;font-size:12px;cursor:pointer;background:transparent}
	.nai-card{border:1px dashed var(--primary,#0f766e);border-radius:10px;padding:8px 10px;font-size:12px}
	.nai-foot{display:flex;gap:6px;padding:10px;border-top:1px solid var(--border-color,#e2e8f0)}
	.nai-foot textarea{flex:1;resize:none;height:42px}
	.nai-meta{font-size:11px;color:var(--text-muted,#64748b);padding:0 12px 6px}`;

	let agents = [], history = [], busy = false, $panel;

	function build() {
		$("<style>").text(CSS).appendTo("head");
		$(`<button class="nai-fab" title="${__("Neotec AI")} (Ctrl+Shift+A)">✨</button>`).appendTo("body").on("click", toggle);
		$panel = $(`<div class="nai-panel" role="dialog" aria-label="Neotec AI">
			<div class="nai-head"><b>✨</b><select class="form-control input-xs nai-agent"></select>
				<button class="btn btn-xs btn-default nai-scan" title="${__("Scan a supplier invoice")}">📄</button>
				<button class="btn btn-xs btn-default nai-new" title="${__("New chat")}">↺</button>
				<button class="btn btn-xs btn-default nai-close">✕</button></div>
			<div class="nai-body"></div><div class="nai-meta"></div>
			<div class="nai-foot"><textarea class="form-control" placeholder="${__("Ask about your business…")}"></textarea>
				<button class="btn btn-primary btn-sm nai-send">${__("Ask")}</button></div></div>`).appendTo("body");
		$panel.find(".nai-close").on("click", toggle);
		$panel.find(".nai-new").on("click", reset);
		$panel.find(".nai-scan").on("click", scanInvoice);
		$panel.find(".nai-send").on("click", send);
		$panel.find("textarea").on("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
		$panel.find(".nai-agent").on("change", reset);
		$(document).on("keydown", (e) => { if (e.ctrlKey && e.shiftKey && (e.key === "A" || e.key === "a")) { e.preventDefault(); toggle(); } });
	}

	function toggle() {
		$panel.toggleClass("on");
		if ($panel.hasClass("on") && !agents.length) loadAgents();
		if ($panel.hasClass("on")) $panel.find("textarea").trigger("focus");
	}

	function loadAgents() {
		frappe.call("neotec_saas.neotec_ai.copilot.agents").then((r) => {
			agents = (r.message && r.message.agents) || [];
			const $s = $panel.find(".nai-agent").empty();
			agents.forEach((a) => $s.append(`<option value="${esc(a.name)}" ${a.default ? "selected" : ""}>${esc(a.icon)} ${esc(a.label)}</option>`));
			reset();
		});
	}

	function current() { return agents.find((a) => a.name === $panel.find(".nai-agent").val()) || agents[0] || {}; }

	function reset() {
		history = [];
		const a = current(), $b = $panel.find(".nai-body").empty();
		$b.append(`<div class="nai-msg nai-a"><p><b>${esc(a.label || __("Neotec AI"))}</b></p><p>${esc(a.description || "")}</p></div>`);
		const $c = $('<div class="nai-chips"></div>').appendTo($b);
		(a.prompts || []).forEach((p) => $(`<button class="nai-chip">${esc(p)}</button>`).appendTo($c).on("click", () => { $panel.find("textarea").val(p); send(); }));
	}

	function add(role, html) {
		const $m = $(`<div class="nai-msg ${role === "user" ? "nai-u" : "nai-a"}">${html}</div>`).appendTo($panel.find(".nai-body"));
		$panel.find(".nai-body").scrollTop(1e6);
		return $m;
	}

	function send() {
		const q = ($panel.find("textarea").val() || "").trim();
		if (!q || busy) return;
		busy = true;
		$panel.find("textarea").val("");
		add("user", esc(q));
		const $wait = add("assistant", `<p>${__("Thinking…")}</p>`);
		const ctx = cur_frm && !cur_frm.is_new() && frappe.get_route()[0] === "Form" ? { context_doctype: cur_frm.doctype, context_name: cur_frm.doc.name } : {};
		frappe.call({ method: "neotec_saas.neotec_ai.copilot.ask", args: { question: q, agent: current().name, history: JSON.stringify(history), ...ctx } })
			.then((r) => {
				const m = r.message || {};
				$wait.html(md(m.answer || __("No answer")));
				(m.proposals || []).forEach((p) => {
					const rows = Object.entries(p.summary || {}).slice(0, 6).map(([k, v]) => `${esc(k)}: <b>${esc(v)}</b>`).join("<br>");
					const $card = $(`<div class="nai-card"><div><b>${__("Draft")} ${esc(__(p.doctype))}</b>${p.lines ? ` · ${p.lines} ${__("lines")}` : ""}</div><div>${rows}</div>
						<button class="btn btn-xs btn-primary" style="margin-top:6px">${__("Create draft")}</button></div>`).appendTo($wait);
					$card.find("button").on("click", function () {
						$(this).prop("disabled", true);
						frappe.call({ method: "neotec_saas.neotec_ai.tools.confirm_draft", args: { proposal_id: p.id } })
							.then((x) => { $card.find("button").replaceWith(`<a href="${x.message.route}">${__("Open")} ${esc(x.message.name)} →</a>`); })
							.catch(() => $(this).prop("disabled", false));
					});
				});
				(m.links || []).forEach((l) => $wait.append(`<div><a href="${esc(l)}">${esc(l)} →</a></div>`));
				history.push({ role: "user", content: q }, { role: "assistant", content: m.answer || "" });
				$panel.find(".nai-meta").text(m.credits_left != null ? __("AI credits left: {0}", [m.credits_left]) : "");
			})
			.catch(() => $wait.html(`<p>${__("Something went wrong. Please try again.")}</p>`))
			.finally(() => { busy = false; });
	}

	// ---------------------------------------------------------------- scan supplier invoice
	function scanInvoice() {
		new frappe.ui.FileUploader({
			restrictions: { allowed_file_types: [".pdf", ".png", ".jpg", ".jpeg", ".webp"] },
			make_attachments_public: false,
			on_success(file) {
				frappe.call({ method: "neotec_saas.neotec_ai.document.scan_purchase_invoice", args: { file_url: file.file_url }, freeze: true, freeze_message: __("Reading the invoice…") })
					.then((r) => reviewScan(r.message, file.file_url));
			},
		});
	}

	function reviewScan(res, file_url) {
		const d0 = res.data || {};
		const d = new frappe.ui.Dialog({
			title: __("Scanned supplier invoice"),
			size: "large",
			fields: [
				{ fieldtype: "HTML", fieldname: "warn" },
				{ fieldname: "supplier", fieldtype: "Link", options: "Supplier", label: __("Supplier"), reqd: 1, default: res.supplier,
					description: `${esc(d0.supplier_name || "")} ${d0.supplier_vat ? "· VAT " + esc(d0.supplier_vat) : ""}` },
				{ fieldname: "company", fieldtype: "Link", options: "Company", label: __("Company"), reqd: 1, default: frappe.defaults.get_user_default("Company") },
				{ fieldtype: "Column Break" },
				{ fieldname: "bill_no", fieldtype: "Data", label: __("Supplier Invoice No"), default: d0.invoice_number },
				{ fieldname: "total", fieldtype: "Currency", label: __("Total on the invoice"), default: d0.total, read_only: 1 },
				{ fieldtype: "Section Break" },
				{ fieldname: "items", fieldtype: "Table", label: __("Lines"), cannot_add_rows: false, in_place_edit: true, data: res.items,
					fields: [
						{ fieldname: "description", fieldtype: "Data", label: __("Description"), in_list_view: 1, columns: 4 },
						{ fieldname: "item_code", fieldtype: "Link", options: "Item", label: __("Item"), in_list_view: 1, reqd: 1, columns: 3 },
						{ fieldname: "qty", fieldtype: "Float", label: __("Qty"), in_list_view: 1, columns: 1 },
						{ fieldname: "rate", fieldtype: "Currency", label: __("Rate"), in_list_view: 1, columns: 2 },
					] },
			],
			primary_action_label: __("Create draft Purchase Invoice"),
			primary_action(v) {
				const data = Object.assign({}, d0, { invoice_number: v.bill_no });
				frappe.call({ method: "neotec_saas.neotec_ai.document.create_purchase_invoice",
					args: { data: JSON.stringify(data), supplier: v.supplier, company: v.company, items: JSON.stringify(v.items), file_url }, freeze: true })
					.then((r) => { d.hide(); frappe.set_route("Form", "Purchase Invoice", r.message.name); });
			},
		});
		const w = (res.warnings || []).map((x) => `<li>${esc(x)}</li>`).join("");
		d.fields_dict.warn.$wrapper.html(w ? `<div class="alert alert-warning"><b>${__("Check before saving")}</b><ul>${w}</ul></div>` : `<div class="alert alert-success">${__("VAT number and totals look consistent.")}</div>`);
		d.show();
	}

	// ---------------------------------------------------------------- AI actions on forms
	const actionCache = {};
	const getActions = (dt) => actionCache[dt] ? Promise.resolve(actionCache[dt])
		: frappe.call({ method: "neotec_saas.neotec_ai.actions.available", args: { doctype: dt } }).then((r) => (actionCache[dt] = r.message || []));
	$(document).on("form-refresh", (e, frm) => {
		if (!frappe.boot.nsaas_ai || !frm || frm.is_new()) return;
		getActions(frm.doctype).then((list) => {
			(list || []).forEach((a) =>
				frm.add_custom_button(a.label, () =>
					frappe.call({ method: "neotec_saas.neotec_ai.actions.run", args: { action: a.action, doctype: frm.doctype, name: frm.doc.name }, freeze: true, freeze_message: __("Neotec AI is writing…") })
						.then((x) => {
							const res = x.message || {};
							const d = new frappe.ui.Dialog({
								title: a.label,
								fields: [{ fieldname: "text", fieldtype: "Small Text", default: res.text }],
								primary_action_label: res.target_field && frm.fields_dict[res.target_field] ? __("Use as description") : __("Copy"),
								primary_action(v) {
									if (res.target_field && frm.fields_dict[res.target_field]) { frm.set_value(res.target_field, v.text); frappe.show_alert(__("Inserted - save the form to keep it")); }
									else frappe.utils.copy_to_clipboard(v.text);
									d.hide();
								},
							});
							d.show();
						}),
				"✨ AI")
			);
		});
	});

	$(document).on("app_ready", () => { if (frappe.boot && frappe.boot.nsaas_ai) build(); });
})();
