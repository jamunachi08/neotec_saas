frappe.query_reports["ZATCA Compliance Audit"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company" },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.add_months(frappe.datetime.get_today(), -1) },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", default: frappe.datetime.get_today() },
		{ fieldname: "invoice_kind", label: __("Kind"), fieldtype: "Select", options: "\nStandard\nSimplified" },
		{ fieldname: "status", label: __("Status"), fieldtype: "Select",
			options: "\nPending\nCleared\nCleared with Warnings\nReported\nReported with Warnings\nRejected\nFailed\nPhase 1" },
		{ fieldname: "only_attention", label: __("Only Needing Attention"), fieldtype: "Check" },
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (column.fieldname === "attention" && data && data.attention) value = `<span style="color:#b91c1c;font-weight:600">${value}</span>`;
		return value;
	},
};
