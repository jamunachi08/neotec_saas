frappe.ui.form.on("SaaS Website", {
	refresh(frm) {
		frm.add_custom_button(__("View Website"), () => window.open("/saas"));
		frm.add_custom_button(__("View Signup Page"), () => window.open("/signup"));
		frm.set_intro(__("Changes appear on the website as soon as you save. Brand colour and logo are also sent to customer ERPs when 'Use These Colours In Customer ERPs' is ticked."));
	},
});
