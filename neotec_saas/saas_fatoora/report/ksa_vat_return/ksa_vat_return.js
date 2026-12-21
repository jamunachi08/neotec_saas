frappe.query_reports["KSA VAT Return"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", reqd: 1, default: frappe.defaults.get_user_default("Company") },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", reqd: 1,
			default: (() => { const d = frappe.datetime.str_to_obj(frappe.datetime.get_today()); return frappe.datetime.obj_to_str(new Date(d.getFullYear(), Math.floor(d.getMonth() / 3) * 3, 1)); })() },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", reqd: 1, default: frappe.datetime.get_today() },
		{ fieldname: "corrections", label: __("Box 14: Corrections"), fieldtype: "Currency" },
		{ fieldname: "credit_carried_forward", label: __("Box 15: Credit Carried Forward"), fieldtype: "Currency" },
		{ fieldname: "show_invoices", label: __("Show Invoices"), fieldtype: "Check" },
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (!data) return value;
		if (data.section) return `<b style="color:var(--text-color)">${value}</b>`;
		if (data.bold) value = `<b>${value}</b>`;
		if (column.fieldname === "vat" && data.info && /Difference|الفرق/.test(data.description || "") && Math.abs(data.vat) > 1)
			value = `<span style="color:#b91c1c;font-weight:700">${value}</span>`;
		return value;
	},
};
