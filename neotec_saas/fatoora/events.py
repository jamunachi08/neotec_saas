"""Sales Invoice / POS Invoice hooks: sign, clear (B2B) or report (B2C) with ZATCA."""

import base64
import json

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, flt, now_datetime

from . import mapper
from .utils import device_credentials, get_device
from .zatca import qr as qrmod
from .zatca import signer, ubl
from .zatca.api_client import ZatcaClient, interpret
from .zatca.constants import INITIAL_PIH

FINAL_OK = ("Cleared", "Cleared with Warnings", "Reported", "Reported with Warnings")
SUBTYPE_LABEL = {"invoice": "Invoice", "credit": "Credit Note", "debit": "Debit Note"}


def _skip(doc) -> bool:
	if doc.doctype == "Sales Invoice" and cint(doc.get("is_consolidated")):
		return True  # POS invoices were already handled individually
	return bool(frappe.flags.in_import or frappe.flags.in_migrate)


def on_submit(doc, method=None):
	if _skip(doc):
		return
	device = get_device(doc.company, doc.get("pos_profile"))
	if not device:
		return
	if device.phase.startswith("Phase 1"):
		_phase1(doc, device)
	else:
		_phase2(doc, device)


def before_cancel(doc, method=None):
	status = doc.get("fatoora_status")
	if status in FINAL_OK:
		frappe.throw(
			_("This invoice was already {0} by ZATCA and cannot be cancelled. Issue a Credit Note (Return) instead.").format(status),
			title=_("ZATCA"),
		)


# ---------------------------------------------------------------- Phase 1
def _phase1(doc, device):
	ts = f"{doc.posting_date}T{frappe.utils.get_time(doc.posting_time).strftime('%H:%M:%S')}"
	qr = qrmod.phase1_qr(
		device.get("seller_name_ar") or device.seller_name, device.vat_number, ts, f"{abs(flt(doc.grand_total)):.2f}", f"{abs(flt(doc.total_taxes_and_charges)):.2f}"
	)
	fi = _new_log(doc, device, status="Phase 1")
	fi.qr_code = qr
	fi.grand_total, fi.vat_total = abs(flt(doc.grand_total)), abs(flt(doc.total_taxes_and_charges))
	fi.insert(ignore_permissions=True)
	_set_invoice_fields(doc, status="Phase 1", qr=qr, log=fi.name)


# ---------------------------------------------------------------- Phase 2
def _phase2(doc, device):
	if device.status != "Active":
		frappe.throw(
			_("ZATCA device {0} is not onboarded yet (status: {1}). Open it and click 'Connect to ZATCA'.").format(device.name, device.status),
			title=_("ZATCA"),
		)
	# serialise the invoice chain for this device
	frappe.db.sql("select name from `tabFatoora Device` where name=%s for update", device.name)
	icv, pih = frappe.db.get_value("Fatoora Device", device.name, ["icv", "last_invoice_hash"])
	icv = cint(icv) + 1
	pih = pih or INITIAL_PIH

	data = mapper.invoice_to_dict(doc, device, icv, pih)
	xml, totals = ubl.build_unsigned(data)
	token, secret, key = device_credentials(device)
	signed = signer.sign(xml, totals, data, key, token)

	diff = abs(flt(totals["tax_inclusive"]) - abs(flt(doc.grand_total)))
	fi = _new_log(doc, device, status="Pending")
	fi.update(
		{
			"invoice_kind": data["type"].title(),
			"invoice_subtype": SUBTYPE_LABEL[data["subtype"]],
			"uuid": data["uuid"],
			"icv": icv,
			"pih": pih,
			"invoice_hash": signed["invoice_hash"],
			"qr_code": signed["qr"],
			"signed_xml": signed["xml"],
			"grand_total": flt(totals["tax_inclusive"]),
			"vat_total": flt(totals["tax_total"]),
		}
	)
	if diff > 0.01:
		fi.zatca_response = json.dumps({"note": f"ERPNext total {doc.grand_total} differs from ZATCA total {totals['tax_inclusive']} by {diff:.2f} (rounding / non 'On Net Total' charges)"})
	fi.insert(ignore_permissions=True)
	frappe.db.set_value("Fatoora Device", device.name, {"icv": icv, "last_invoice_hash": signed["invoice_hash"]}, update_modified=False)
	_set_invoice_fields(doc, status="Pending", qr=signed["qr"], log=fi.name, uuid=data["uuid"])

	if data["type"] == "standard":
		status = send(fi.name, raise_on_fail=cint(device.block_on_clearance_failure))
		if status not in FINAL_OK and cint(device.block_on_clearance_failure):
			frappe.throw(_("ZATCA clearance failed: {0}").format(status), title=_("ZATCA"))
	elif cint(device.report_immediately):
		frappe.enqueue(
			"neotec_saas.fatoora.events.send", queue="short", fatoora_invoice=fi.name, enqueue_after_commit=True
		)


def _new_log(doc, device, status):
	fi = frappe.new_doc("Fatoora Invoice")
	fi.update(
		{
			"reference_doctype": doc.doctype,
			"reference_name": doc.name,
			"company": doc.company,
			"device": device.name,
			"environment": device.environment,
			"status": status,
		}
	)
	return fi


def _set_invoice_fields(doc, status, qr=None, log=None, uuid=None):
	vals = {"fatoora_status": status}
	if qr is not None:
		vals["fatoora_qr"] = qr
	if log:
		vals["fatoora_invoice"] = log
	if uuid:
		vals["fatoora_uuid"] = uuid
	for k, v in vals.items():
		doc.set(k, v)
	frappe.db.set_value(doc.doctype, doc.name, vals, update_modified=False)


def _qr_from_cleared(xml_b64: str) -> str | None:
	try:
		from lxml import etree

		root = etree.fromstring(base64.b64decode(xml_b64))
		ns = {
			"cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
			"cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
		}
		vals = root.xpath("//cac:AdditionalDocumentReference[cbc:ID='QR']//cbc:EmbeddedDocumentBinaryObject/text()", namespaces=ns)
		return vals[0] if vals else None
	except Exception:
		return None


def _check_send_permission():
	if not ({"System Manager", "Fatoora Manager", "Accounts Manager", "Accounts User"} & set(frappe.get_roles())):
		frappe.throw(_("Not permitted"), frappe.PermissionError)


@frappe.whitelist()
def retry(fatoora_invoice: str) -> str:
	_check_send_permission()
	return send(fatoora_invoice)


def send(fatoora_invoice: str, raise_on_fail: int = 0) -> str:
	"""Clear (standard) or report (simplified) one Fatoora Invoice. Safe to call repeatedly."""
	fi = frappe.get_doc("Fatoora Invoice", fatoora_invoice)
	if fi.status in FINAL_OK:
		return fi.status
	device = frappe.get_doc("Fatoora Device", fi.device)
	token, secret, _key = device_credentials(device)
	client = ZatcaClient(device.environment)
	xml_b64 = base64.b64encode(fi.signed_xml.encode("utf-8")).decode()
	mode = "clearance" if fi.invoice_kind == "Standard" else "reporting"
	try:
		if mode == "clearance":
			code, data = client.clear(token, secret, fi.invoice_hash, fi.uuid, xml_b64)
			status = interpret(code, data, "clearance")
			if status == "Clearance Switched Off":
				code, data = client.report(token, secret, fi.invoice_hash, fi.uuid, xml_b64)
				status = interpret(code, data, "reporting")
		else:
			code, data = client.report(token, secret, fi.invoice_hash, fi.uuid, xml_b64)
			status = interpret(code, data, "reporting")
	except Exception as exc:
		code, data, status = 0, {"error": str(exc)}, "Failed"
		if cint(raise_on_fail):
			frappe.log_error(title=_("ZATCA send failed"), message=frappe.get_traceback())

	if status == "Duplicate":
		status = "Reported" if mode == "reporting" else "Cleared"
	if status in ("Auth Error",):
		status = "Failed"

	vals = {
		"status": status if status in ("Cleared", "Cleared with Warnings", "Reported", "Reported with Warnings", "Rejected") else "Failed",
		"attempts": cint(fi.attempts) + 1,
		"last_attempt": now_datetime(),
		"zatca_response": json.dumps({"http": code, "body": data}, indent=1, ensure_ascii=False)[:100000],
	}
	qr = None
	if mode == "clearance" and (data or {}).get("clearedInvoice"):
		vals["cleared_xml"] = base64.b64decode(data["clearedInvoice"]).decode("utf-8", "ignore")
		qr = _qr_from_cleared(data["clearedInvoice"])
		if qr:
			vals["qr_code"] = qr
	frappe.db.set_value("Fatoora Invoice", fi.name, vals, update_modified=True)
	inv_vals = {"fatoora_status": vals["status"]}
	if qr:
		inv_vals["fatoora_qr"] = qr
	frappe.db.set_value(fi.reference_doctype, fi.reference_name, inv_vals, update_modified=False)
	if vals["status"] in ("Cleared", "Cleared with Warnings") and cint(frappe.db.get_value("Fatoora Device", fi.device, "attach_pdf_a3")):
		frappe.enqueue(
			"neotec_saas.fatoora.pdf.attach", queue="short", doctype=fi.reference_doctype, name=fi.reference_name,
			enqueue_after_commit=True,
		)
	return vals["status"]


def retry_delay_minutes(attempts: int) -> int:
	"""Back-off between attempts: 10, 10, 20, 40, then every 60 minutes."""
	return min(10 * (2 ** max(int(attempts or 0) - 1, 0)), 60) if attempts else 0


def retry_pending():
	"""Every 10 minutes: re-send invoices still pending/failed. With the back-off, an
	invoice is retried about 70 times across 3 days (the 24-hour B2C window is covered
	many times over), oldest first so the PIH chain order is kept."""
	now = now_datetime()
	cutoff = add_to_date(now, hours=-72)
	rows = frappe.get_all(
		"Fatoora Invoice",
		filters={"status": ["in", ["Pending", "Failed"]], "creation": [">", cutoff], "attempts": ["<", 100]},
		fields=["name", "attempts", "last_attempt"],
		order_by="icv asc",
		limit=500,
	)
	for r in rows:
		if r.last_attempt and add_to_date(r.last_attempt, minutes=retry_delay_minutes(r.attempts)) > now:
			continue
		try:
			send(r.name)
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"ZATCA retry failed {r.name}")


def alert_unsent():
	"""Hourly: email Fatoora Managers about invoices not accepted by ZATCA after 12 hours
	(B2C must be reported within 24h) or rejected. One email per invoice per day."""
	since = add_to_date(now_datetime(), hours=-12)
	rows = frappe.get_all(
		"Fatoora Invoice",
		filters={"status": ["in", ["Pending", "Failed", "Rejected"]], "creation": ["<", since]},
		fields=["name", "reference_name", "company", "status", "invoice_kind", "creation"],
		limit=200,
	)
	fresh = [r for r in rows if not frappe.cache.get_value(f"nsaas_zatca_alert:{r.name}")]
	if not fresh:
		return
	users = {
		u.parent for u in frappe.get_all("Has Role", filters={"role": ["in", ["Fatoora Manager", "System Manager"]], "parenttype": "User"}, fields=["parent"])
		if u.parent not in ("Administrator", "Guest")
	}
	users = [u for u in users if frappe.db.get_value("User", u, "enabled")]
	if users:
		lines = "".join(f"<li>{frappe.utils.escape_html(r.reference_name)} ({r.company}) - {_(r.status)}, {_(r.invoice_kind)}</li>" for r in fresh)
		frappe.sendmail(
			recipients=users,
			subject=_("{0} invoices are not yet accepted by ZATCA").format(len(fresh)),
			message=_("These invoices need attention (see the ZATCA Compliance Audit report):") + f"<ul>{lines}</ul>",
		)
	for r in fresh:
		frappe.cache.set_value(f"nsaas_zatca_alert:{r.name}", 1, expires_in_sec=86400)


@frappe.whitelist()
def resend_for_invoice(doctype: str, name: str) -> str:
	_check_send_permission()
	frappe.has_permission(doctype, "read", name, throw=True)
	fi = frappe.db.get_value(doctype, name, "fatoora_invoice")
	if not fi:
		frappe.throw(_("No ZATCA record for this invoice"))
	return send(fi)
