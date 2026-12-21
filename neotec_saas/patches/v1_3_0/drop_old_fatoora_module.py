"""1.3.0: the ZATCA engine moved from module "Fatoora" to "SaaS Fatoora".

The standalone Neotec Fatoora app also has a module called "Fatoora", so the two apps
clashed on any bench that had both. Model sync has already moved the Fatoora DocTypes,
reports, print formats, page and workspace to "SaaS Fatoora"; this removes the old,
now empty Module Def when it belongs to neotec_saas.
"""

import frappe

OLD_MODULE = "Fatoora"
NEW_MODULE = "SaaS Fatoora"
MODULE_LINKED = ("DocType", "Report", "Page", "Print Format", "Workspace", "Dashboard Chart", "Number Card", "Web Form", "Notification")


def execute():
	if "neotec_fatoora" in frappe.get_installed_apps():
		return
	if frappe.db.get_value("Module Def", OLD_MODULE, "app_name") != "neotec_saas":
		return
	for doctype in MODULE_LINKED:
		if frappe.db.table_exists(doctype) and frappe.db.has_column(doctype, "module"):
			frappe.db.sql(f"update `tab{doctype}` set module = %s where module = %s", (NEW_MODULE, OLD_MODULE))
	frappe.db.delete("Module Def", {"name": OLD_MODULE})
	frappe.clear_cache()
