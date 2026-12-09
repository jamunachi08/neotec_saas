// Brand colour + logo pushed from the control plane (SaaS Website > Theme)
$(document).on("app_ready", () => {
	const th = frappe.boot && frappe.boot.nsaas_theme;
	if (!th) return;
	if (th.primary && /^#[0-9a-fA-F]{3,8}$/.test(th.primary)) {
		const css = `:root, [data-theme] { --primary: ${th.primary}; --btn-primary: ${th.primary}; --primary-color: ${th.primary};
			--blue-500: ${th.primary}; --sidebar-select-color: color-mix(in srgb, ${th.primary} 12%, transparent); }`;
		$("<style id='nsaas-theme'>").text(css).appendTo("head");
	}
	if (th.logo) {
		$(".navbar-brand .app-logo, .navbar-home img").attr("src", th.logo);
	}
});

// Subscription banner for tenant sites (trial / past due / read-only / suspended)
$(document).on("app_ready", () => {
	const s = frappe.boot && frappe.boot.nsaas;
	if (!s || !s.status) return;
	const show = ["Trial", "Past Due", "Read Only", "Suspended"].includes(s.status) || (s.days_left !== null && s.days_left <= 7);
	if (!show) return;
	let msg;
	if (s.status === "Trial") msg = s.days_left >= 0 ? __("Trial: {0} days left on the {1} plan.", [s.days_left, s.plan || ""]) : __("Your trial has ended.");
	else if (s.status === "Past Due") msg = __("Payment is overdue. Pay now to avoid interruption.");
	else if (s.status === "Read Only") msg = __("Your subscription ended - data is read-only.");
	else if (s.status === "Suspended") msg = __("Your subscription is suspended.");
	else msg = __("Your subscription renews in {0} days.", [s.days_left]);
	const color = ["Past Due", "Read Only", "Suspended"].includes(s.status) ? "#b91c1c" : "#0f766e";
	const $bar = $(`<div class="nsaas-banner" style="background:${color};color:#fff;padding:6px 16px;font-size:13px;display:flex;gap:12px;align-items:center;justify-content:center;">
		<span>${frappe.utils.escape_html(msg)}</span>
		${s.account_url ? `<a href="${s.account_url}" target="_blank" style="background:#fff;color:${color};padding:2px 10px;border-radius:6px;font-weight:600;text-decoration:none;">${__("Manage subscription")}</a>` : ""}
	</div>`);
	$("body").prepend($bar);
});
