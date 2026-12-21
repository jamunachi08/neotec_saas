"""Sales Invoice / POS Invoice hooks: sign, clear (B2B) or report (B2C) with ZATCA.
Self-billed Purchase Invoices are cleared the same way, with the supplier as seller."""

import base64
import json

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, flt, now_datetime

from . import mapper
from .utils import device_credentials, get_device
from .zatca import qr as qrmod
from .zatca import signer, ubl
from .zatca.api_client import ZatcaClient, interpret, messages
from .zatca.constants import INITIAL_PIH

FINAL_OK = ("Cleared", "Cleared with Warnings", "Reported", "Reported with Warnings")
SUBTYPE_LABEL = {"invoice": "Invoice", "credit": "Credit Note", "debit": "Debit Note", "prepayment": "Prepayment Invoice"}


def _skip(doc) -> bool:
	if doc.doctype == "Purchase Invoice" and not cint(doc.get("fatoora_self_billed")):
		return True  # only self-billed purchase invoices are e-invoices
	if doc.doctype == "Sales Invoice" and cint(doc.get("is_consolidated")):
		return True  # POS invoices were already handled individually
	if cint(doc.get("fatoora_pmm")):
		doc.add_comment("Info", _("Profit margin scheme invoice: not sent to ZATCA"))
		return True
	return bool(frappe.flags.in_import or frappe.flags.in_migrate)


def on_submit(doc, method=None):
	if _skip(doc):
		return
	device = get_device(doc.company, doc.get("pos_profile"), doc.get("branch"), doc.get("cost_center"), doc.get("owner"))
	if not device:
		if doc.doctype == "Purchase Invoice":
			frappe.throw(_("A self-billed invoice needs a ZATCA device for {0}").format(doc.company), title=_("ZATCA"))
		return
	if doc.doctype == "Purchase Invoice" and device.phase.startswith("Phase 1"):
		frappe.throw(_("Self-billed invoices need a Phase 2 device"), title=_("ZATCA"))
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

	data = mapper.to_dict(doc, device, icv, pih)
	xml, totals = ubl.build_unsigned(data)
	token, secret, key = device_credentials(device)
	signed = signer.sign(xml, totals, data, key, token)

	# local business-rule validation before anything is recorded or sent
	from .monitor import settings as fatoora_settings
	from .zatca import rules

	mode = fatoora_settings().get("local_validation") or "Block On Errors"
	issues = [] if mode == "Off" else rules.validate(signed["xml"])
	errors = [i for i in issues if i["level"] == "error"]
	if errors and mode == "Block On Errors":
		frappe.throw(
			_("This invoice would be rejected by ZATCA:") + "<ul>" + "".join(
				f"<li><b>{frappe.utils.escape_html(i['code'])}</b> {frappe.utils.escape_html(i['message'])}</li>" for i in errors[:15]) + "</ul>",
			title=_("ZATCA - check the invoice"),
		)
	local_notes = "\n".join(f"{i['code']} {i['message']}" for i in issues)[:2000] or None

	expected = abs(flt(doc.rounded_total)) if (flt(totals["rounding"]) and doc.get("rounded_total")) else abs(flt(doc.grand_total))
	diff = abs(flt(totals["payable"]) - expected)
	erp_vat = _erp_vat(doc) + float(sum(p["tax"] for p in totals["prepayments"]))
	fi = _new_log(doc, device, status="Pending")
	fi.update(
		{
			"invoice_kind": data["type"].title(),
			"invoice_subtype": SUBTYPE_LABEL[data["subtype"]],
			"transaction_code": ubl.transaction_code(data["type"], data.get("flags")),
			"prepaid_amount": flt(totals["prepaid"]),
			"vat_difference": flt(erp_vat - float(totals["tax_total"]), 2),
			"local_warnings": local_notes,
			"uuid": data["uuid"],
			"icv": icv,
			"pih": pih,
			"invoice_hash": signed["invoice_hash"],
			"qr_code": signed["qr"],
			"grand_total": flt(totals["tax_inclusive"]),
			"vat_total": flt(totals["tax_total"]),
		}
	)
	if data["type"] != "standard":
		fi.report_deadline = add_to_date(fi.issued_on, hours=24)
	if diff > 0.01:
		fi.zatca_response = json.dumps({"note": f"ERPNext amount due {expected} differs from the ZATCA amount due {totals['payable']} by {diff:.2f} (rounding or tax rows not sent as VAT)"})
	fi.insert(ignore_permissions=True)
	from . import xml_store

	xml_store.save(fi.name, {"signed_xml": signed["xml"]})  # direct write: doc.insert would clean it as HTML
	frappe.db.set_value("Fatoora Device", device.name, {"icv": icv, "last_invoice_hash": signed["invoice_hash"]}, update_modified=False)
	_set_invoice_fields(doc, status="Pending", qr=signed["qr"], log=fi.name, uuid=data["uuid"])

	from .monitor import enabled

	from .syncinfo import note

	if not enabled():
		note(fi.name, _("Sending to ZATCA is paused in Fatoora Settings ('Send Invoices To ZATCA' is off)."), doc.doctype, doc.name)
		return  # sending paused in Fatoora Settings: the invoice waits as Pending
	if data["type"] != "standard" and (fatoora_settings().get("b2c_mode") or "") == "Send In Batches":
		note(fi.name, _("Waiting for the next 10-minute batch."), doc.doctype, doc.name)
		return  # picked up by the 10-minute job, well inside the 24-hour limit
	if data["type"] != "standard":
		note(fi.name, _("Queued: it is sent within a few minutes.") if cint(device.report_immediately)
			else _("Waiting for the next 10-minute run of background sending."), doc.doctype, doc.name)
	if data["type"] == "standard":
		status = send(fi.name, raise_on_fail=cint(device.block_on_clearance_failure))
		if status not in FINAL_OK and cint(device.block_on_clearance_failure):
			last = getattr(frappe.local, "fatoora_last_call", None)
			if last:  # the submit rolls back; keep the failed call in the API log
				frappe.enqueue("neotec_saas.saas_fatoora.monitor.record_after_rollback", queue="short", row=last)
			msg = (frappe.db.get_value("Fatoora Invoice", fi.name, "last_message") or "")[:500]
			frappe.throw(_("ZATCA clearance failed: {0}").format(status) + (f"<br><br>{frappe.utils.escape_html(msg)}" if msg else ""), title=_("ZATCA"))
	elif cint(device.report_immediately):
		frappe.enqueue(
			"neotec_saas.saas_fatoora.events.send", queue="short", fatoora_invoice=fi.name, enqueue_after_commit=True
		)


def _erp_vat(doc) -> float:
	"""VAT on the ERPNext invoice: VAT-account rows only (charge accounts excluded)."""
	from .tax_setup import charge_account_set, is_vat_row, vat_accounts

	if doc.doctype == "Purchase Invoice":
		return mapper.purchase_vat(doc)
	accs, charges = vat_accounts(doc.company), charge_account_set(doc.company)
	return abs(flt(sum(flt(t.tax_amount_after_discount_amount if t.get("tax_amount_after_discount_amount") is not None else t.tax_amount)
		for t in doc.get("taxes") or [] if is_vat_row(t, accs, charges)), 2))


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
			"posting_date": doc.posting_date,
			"issued_on": _issued_on(doc),
		}
	)
	return fi


def _issued_on(doc):
	return frappe.utils.get_datetime(f"{doc.posting_date} {frappe.utils.get_time(doc.posting_time or '00:00:00')}")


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
	"""Clear (standard) or report (simplified) one Fatoora Invoice. Safe to call repeatedly.
	Whatever goes wrong is recorded on the record and the invoice, never only in a log."""
	try:
		return _send(fatoora_invoice, raise_on_fail)
	except Exception as exc:
		from .syncinfo import note

		frappe.log_error(title=f"ZATCA send failed {fatoora_invoice}", message=frappe.get_traceback())
		attempts = cint(frappe.db.get_value("Fatoora Invoice", fatoora_invoice, "attempts")) + 1
		nxt = add_to_date(now_datetime(), minutes=retry_delay_minutes(attempts))
		text = _("Could not be sent: {0}: {1}. Next try at {2}.").format(exc.__class__.__name__, str(exc)[:300], str(nxt)[:16])
		note(fatoora_invoice, text, status="Failed", attempts=attempts, last_attempt=now_datetime(), next_attempt=nxt, last_message=text[:1000])
		ref = frappe.db.get_value("Fatoora Invoice", fatoora_invoice, ["reference_doctype", "reference_name"])
		if ref and ref[0]:
			frappe.db.set_value(ref[0], ref[1], "fatoora_status", "Failed", update_modified=False)
		return "Failed"


def _send(fatoora_invoice: str, raise_on_fail: int = 0) -> str:
	fi = frappe.get_doc("Fatoora Invoice", fatoora_invoice)
	if fi.status in FINAL_OK:
		return fi.status
	from .monitor import api_logger, enabled, on_rejected

	if not enabled():
		from .syncinfo import note

		note(fi.name, _("Sending to ZATCA is paused in Fatoora Settings ('Send Invoices To ZATCA' is off)."), fi.reference_doctype, fi.reference_name)
		return fi.status
	device = frappe.get_doc("Fatoora Device", fi.device)
	token, secret, _key = device_credentials(device)
	frappe.local.fatoora_last_call = None
	client = ZatcaClient(device.environment, logger=api_logger(device, fi))
	from . import xml_store

	try:
		xml = xml_store.signed_xml(fi)
	except frappe.ValidationError as exc:
		frappe.db.set_value("Fatoora Invoice", fi.name, {"status": "Failed", "last_message": str(exc)[:1000], "attempts": cint(fi.attempts) + 1,
			"last_attempt": now_datetime()}, update_modified=True)
		frappe.db.set_value(fi.reference_doctype, fi.reference_name, "fatoora_status", "Failed", update_modified=False)
		return "Failed"
	xml_b64 = base64.b64encode(xml.encode("utf-8")).decode()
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

	msgs = messages(data if isinstance(data, dict) else {})
	first = (msgs["errors"] or msgs["warnings"] or [("", (data or {}).get("error", "") if isinstance(data, dict) else "")])[0]
	vals = {
		"status": status if status in ("Cleared", "Cleared with Warnings", "Reported", "Reported with Warnings", "Rejected") else "Failed",
		"attempts": cint(fi.attempts) + 1,
		"last_attempt": now_datetime(),
		"zatca_response": json.dumps({"http": code, "body": data}, indent=1, ensure_ascii=False)[:100000],
		"http_status": cint(code),
		"response_ms": cint(client.last_ms),
		"error_count": len(msgs["errors"]),
		"warning_count": len(msgs["warnings"]),
		"last_message": f"{first[0]} {first[1]}".strip()[:1000] or None,
	}
	if vals["status"] in FINAL_OK:
		vals["accepted_on"] = now_datetime()
	from .syncinfo import messages_text, result_note

	vals["zatca_messages"] = messages_text(msgs)[:20000] or None
	vals["next_attempt"] = None if vals["status"] in FINAL_OK or vals["status"] == "Rejected" else add_to_date(
		now_datetime(), minutes=retry_delay_minutes(vals["attempts"]))
	err_text = (data or {}).get("error") if isinstance(data, dict) else None
	vals["sync_note"] = result_note(vals["status"], cint(code), msgs, err_text, vals["next_attempt"])[:1000]
	qr = None
	if mode == "clearance" and (data or {}).get("clearedInvoice"):
		vals["cleared_xml"] = base64.b64decode(data["clearedInvoice"]).decode("utf-8", "ignore")
		qr = _qr_from_cleared(data["clearedInvoice"])
		if qr:
			vals["qr_code"] = qr
	frappe.db.set_value("Fatoora Invoice", fi.name, vals, update_modified=True)
	frappe.db.set_value("Fatoora Device", device.name, "last_success" if vals["status"] in FINAL_OK else "last_failure", now_datetime(), update_modified=False)
	if vals["status"] == "Rejected":
		on_rejected(fi.name)
	inv_vals = {"fatoora_status": vals["status"]}
	if frappe.get_meta(fi.reference_doctype).has_field("fatoora_message"):
		inv_vals["fatoora_message"] = vals["sync_note"]
	if qr:
		inv_vals["fatoora_qr"] = qr
	frappe.db.set_value(fi.reference_doctype, fi.reference_name, inv_vals, update_modified=False)
	if vals["status"] in ("Cleared", "Cleared with Warnings") and cint(frappe.db.get_value("Fatoora Device", fi.device, "attach_pdf_a3")):
		frappe.enqueue(
			"neotec_saas.saas_fatoora.pdf.attach", queue="short", doctype=fi.reference_doctype, name=fi.reference_name,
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
	if frappe.get_meta("Fatoora Settings").has_field("last_retry_run"):
		frappe.db.set_single_value("Fatoora Settings", "last_retry_run", now)
		frappe.db.commit()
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
	"""Hourly (kept for the hooks name): see monitor.alert_overdue."""
	from .monitor import alert_overdue

	alert_overdue()


@frappe.whitelist()
def resend_for_invoice(doctype: str, name: str) -> str:
	_check_send_permission()
	frappe.has_permission(doctype, "read", name, throw=True)
	fi = frappe.db.get_value(doctype, name, "fatoora_invoice")
	if not fi:
		frappe.throw(_("No ZATCA record for this invoice"))
	return send(fi)
