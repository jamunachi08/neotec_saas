frappe.pages["nsaas-team"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("My Team"), single_column: true });
	const $body = $('<div class="nsaas-team"></div>').appendTo(page.main);
	let roles = [];

	const load = () =>
		frappe.call("neotec_saas.saas_tenant.api.team").then((r) => {
			roles = r.message.roles;
			const rows = r.message.users
				.map(
					(u) => `<tr>
					<td>${frappe.utils.escape_html(u.full_name || "")}</td>
					<td>${frappe.utils.escape_html(u.name)}</td>
					<td>${u.roles.map((x) => `<span class="indicator-pill blue">${__(x)}</span>`).join(" ")}</td>
					<td>${u.last_login ? frappe.datetime.comment_when(u.last_login) : "-"}</td>
					<td><button class="btn btn-xs btn-default" data-user="${u.name}" data-enabled="${u.enabled ? 0 : 1}">
						${u.enabled ? __("Disable") : __("Enable")}</button></td></tr>`
				)
				.join("");
			$body.html(`<table class="table table-bordered"><thead><tr>
				<th>${__("Name")}</th><th>${__("Email")}</th><th>${__("Roles")}</th><th>${__("Last Login")}</th><th></th>
				</tr></thead><tbody>${rows}</tbody></table>`);
			$body.find("button[data-user]").on("click", function () {
				frappe.call("neotec_saas.saas_tenant.api.set_user_enabled", { user: $(this).data("user"), enabled: $(this).data("enabled") }).then(load);
			});
		});

	page.set_primary_action(__("Invite User"), () => {
		const d = new frappe.ui.Dialog({
			title: __("Invite User"),
			fields: [
				{ fieldname: "full_name", fieldtype: "Data", label: __("Full Name"), reqd: 1 },
				{ fieldname: "email", fieldtype: "Data", options: "Email", label: __("Email"), reqd: 1 },
				{ fieldname: "roles", fieldtype: "MultiCheck", label: __("Roles"), options: roles.map((r) => ({ label: __(r), value: r })), columns: 2 },
			],
			primary_action(v) {
				frappe.call("neotec_saas.saas_tenant.api.invite_user", { email: v.email, full_name: v.full_name, roles: JSON.stringify(v.roles || []) })
					.then(() => { d.hide(); frappe.show_alert({ message: __("Invitation sent"), indicator: "green" }); load(); });
			},
		});
		d.show();
	}, "add");
	load();
};
