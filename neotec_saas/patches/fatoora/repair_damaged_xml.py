"""v1.4.1: restore signed XML that Frappe's HTML clean-up damaged when records were saved.
A record is restored only when the restored invoice's hash equals the hash recorded at signing."""

import frappe


def execute():
	if not frappe.db.table_exists("Fatoora Invoice"):
		return
	from neotec_saas.saas_fatoora.xml_store import repair_all

	res = repair_all()
	if res["failed"]:
		frappe.log_error(title="Neotec Fatoora: XML could not be restored", message="\n".join(res["failed"]))
