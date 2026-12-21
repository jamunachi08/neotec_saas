"""Move the built-in AI from module "Neotec AI" to "SaaS AI".

Before 1.3.0 neotec_saas shipped a module called "Neotec AI" (python package
``neotec_ai``) and a DocType "Neotec AI Log". Both names belong to the separate
neotec_ai app, so neotec_saas could not be installed on a bench that also has
neotec_ai. This patch runs only on sites where neotec_saas itself owns the old
module, and renames its tables in place so no agent, knowledge or log row is lost.
"""

import frappe

RENAMES = [
	("Neotec AI Agent Role", "SaaS AI Agent Role"),
	("Neotec AI Agent", "SaaS AI Agent"),
	("Neotec AI Knowledge", "SaaS AI Knowledge"),
	("Neotec AI Log", "SaaS AI Log"),
]

OLD_MODULE = "Neotec AI"
NEW_MODULE = "SaaS AI"

# (table, column) pairs that store a DocType name and should follow the rename.
REFERENCES = [
	("Version", "ref_doctype"),
	("Comment", "reference_doctype"),
	("Communication", "reference_doctype"),
	("File", "attached_to_doctype"),
	("Activity Log", "reference_doctype"),
	("DocShare", "share_doctype"),
	("ToDo", "reference_type"),
	("User Permission", "allow"),
	("Custom Field", "dt"),
	("Property Setter", "doc_type"),
	("Custom DocPerm", "parent"),
	("Client Script", "dt"),
	("Report", "ref_doctype"),
	("Notification", "document_type"),
	("DocField", "options"),
	("Custom Field", "options"),
]

META_CHILDREN = ["DocField", "DocPerm", "DocType Action", "DocType Link", "DocType State"]


def execute():
	if not _owned_by_this_app():
		return

	for old, new in RENAMES:
		if not frappe.db.exists("DocType", old) or frappe.db.exists("DocType", new):
			continue
		if frappe.db.get_value("DocType", old, "module") != OLD_MODULE:
			continue
		if frappe.db.table_exists(old) and not frappe.db.table_exists(new):
			frappe.db.rename_table(old, new)
		for child in META_CHILDREN:
			if frappe.db.table_exists(child):
				frappe.db.delete(child, {"parent": old, "parenttype": "DocType"})
		frappe.db.delete("DocType", {"name": old})
		for table, column in REFERENCES:
			if frappe.db.table_exists(table) and frappe.db.has_column(table, column):
				frappe.db.sql(
					f"update `tab{table}` set `{column}` = %s where `{column}` = %s",
					(new, old),
				)

	if frappe.db.exists("Module Def", OLD_MODULE) and not frappe.db.count("DocType", {"module": OLD_MODULE}):
		for table, column in (("Workspace", "module"), ("Report", "module"), ("Page", "module"), ("Print Format", "module")):
			if frappe.db.table_exists(table) and frappe.db.has_column(table, column):
				frappe.db.sql(
					f"update `tab{table}` set `{column}` = %s where `{column}` = %s",
					(NEW_MODULE, OLD_MODULE),
				)
		frappe.db.delete("Module Def", {"name": OLD_MODULE})

	frappe.clear_cache()


def _owned_by_this_app():
	"""True only when "Neotec AI" on this site is neotec_saas's, never the neotec_ai app's."""
	if "neotec_ai" in frappe.get_installed_apps():
		return False
	if not frappe.db.exists("Module Def", OLD_MODULE):
		return False
	return frappe.db.get_value("Module Def", OLD_MODULE, "app_name") == "neotec_saas"
