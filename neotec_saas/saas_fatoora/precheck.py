"""Check ZATCA on a draft: run everything that submitting would run, without submitting.

The draft is validated with the same checks as on submit, its e-invoice is built and signed in
memory with the device's real key and counter, and the XML is checked against ZATCA's business
rules. Nothing is saved, nothing is sent and the invoice counter does not move, so the check can
be run as often as needed. The result lists every finding instead of stopping at the first one.
"""

import re

import frappe
from frappe import _
from frappe.utils import cint, date_diff, flt, get_datetime, now_datetime

OK, WARN, ERROR, INFO = "ok", "warning", "error", "info"
DOCTYPES = ("Sales Invoice", "POS Invoice", "Purchase Invoice")


def _clean(text) -> str:
	t = re.sub(r"<\s*(br|/li|/p)\s*/?>", "; ", str(text or ""), flags=re.I)
	t = re.sub(r"<[^>]+>", " ", t)
	return re.sub(r"\s+", " ", t).strip(" ;")


class Report:
	def __init__(self):
		self.items = []

	def add(self, status, title, detail=None, code=None):
		self.items.append({"status": status, "title": title, "detail": _clean(detail) if detail else None, "code": code})

	@property
	def errors(self):
		return [i for i in self.items if i["status"] == ERROR]

	@property
	def warnings(self):
		return [i for i in self.items if i["status"] == WARN]


def _guard(rep: Report, title: str, fn, *args):
	"""Run a validator; record a pass, its error, and any warnings it showed, without showing them."""
	log = frappe.local.message_log if hasattr(frappe.local, "message_log") else None
	mark = len(log) if log is not None else 0
	try:
		fn(*args)
		ok = True
	except frappe.ValidationError as exc:
		rep.add(ERROR, title, str(exc) or exc.__class__.__name__)
		ok = False
	except Exception as exc:  # a crash in a check is a finding, not a reason to hide the rest
		rep.add(ERROR, title, f"{exc.__class__.__name__}: {exc}")
		ok = False
	if log is not None:
		for m in log[mark:]:
			msg = m.get("message") if isinstance(m, dict) else m
			try:
				import json

				msg = json.loads(msg).get("message", msg) if isinstance(msg, str) and msg.startswith("{") else msg
			except ValueError:
				pass
			if ok and msg:
				rep.add(WARN, title, msg)
		del log[mark:]
	if ok:
		rep.add(OK, title)
	return ok


def run(doc) -> dict:
	from . import mapper
	from .events import FINAL_OK, SUBTYPE_LABEL, _erp_vat
	from .monitor import enabled, settings
	from .utils import device_credentials, get_device

	rep = Report()
	out = {"doctype": doc.doctype, "name": doc.name, "items": rep.items, "applies": True, "summary": {}}

	if cint(doc.docstatus) != 0:
		out.update(applies=False, message=_("This invoice is already submitted. ZATCA status: {0}").format(_(doc.get("fatoora_status") or "-")))
		return _verdict(out, rep)
	if doc.doctype == "Purchase Invoice" and not cint(doc.get("fatoora_self_billed")):
		out.update(applies=False, message=_("Only self-billed purchase invoices are e-invoices. Nothing will be sent to ZATCA."))
		return _verdict(out, rep)
	if cint(doc.get("is_consolidated")):
		out.update(applies=False, message=_("Consolidated POS invoice: the POS invoices were sent individually."))
		return _verdict(out, rep)
	if cint(doc.get("fatoora_pmm")):
		out.update(applies=False, message=_("Profit margin scheme invoice: it is not sent to ZATCA."))
		return _verdict(out, rep)

	# ---- device
	device = get_device(doc.company, doc.get("pos_profile"), doc.get("branch"), doc.get("cost_center"), doc.get("owner"))
	if not device:
		if doc.doctype == "Purchase Invoice":
			rep.add(ERROR, _("ZATCA device"), _("A self-billed invoice needs a ZATCA device for {0}").format(doc.company))
		else:
			out.update(applies=False, message=_("{0} has no ZATCA device. Nothing will be sent to ZATCA.").format(doc.company))
		return _verdict(out, rep)
	phase1 = (device.phase or "").startswith("Phase 1")
	out["summary"].update(device=device.name, environment=device.environment, phase=device.phase)
	if phase1:
		if doc.doctype == "Purchase Invoice":
			rep.add(ERROR, _("ZATCA device"), _("Self-billed invoices need a Phase 2 device"))
		else:
			rep.add(INFO, _("ZATCA device"), _("{0} is Phase 1: a QR code is printed and nothing is sent to ZATCA.").format(device.name))
	elif device.status != "Active":
		rep.add(ERROR, _("ZATCA device"), _("{0} is not connected to ZATCA (status: {1}). Open it and click 'Connect to ZATCA'.").format(device.name, _(device.status)))
	else:
		rep.add(OK, _("ZATCA device"), _("{0} · {1} · connected").format(device.name, _(device.environment)))
		if device.get("certificate_expiry"):
			days = date_diff(get_datetime(device.certificate_expiry), now_datetime())
			if days < 0:
				rep.add(ERROR, _("Certificate"), _("The ZATCA certificate expired. Renew it on the device."))
			elif days <= 30:
				rep.add(WARN, _("Certificate"), _("The ZATCA certificate expires in {0} days. Renew it on the device.").format(days))
			else:
				rep.add(OK, _("Certificate"), _("Valid for {0} more days").format(days))
	if not enabled():
		rep.add(WARN, _("Sending"), _("Sending to ZATCA is paused in Fatoora Settings: the invoice will wait as Pending."))

	# ---- data checks that always run, so every problem shows at once
	_data_checks(rep, doc)

	# ---- the same checks as on submit, run on the draft in memory
	original = doc.docstatus
	doc.docstatus = 1  # so the checks that only run on submit run now
	try:
		if doc.doctype == "Purchase Invoice":
			from .scenarios import validate_purchase

			_guard(rep, _("Supplier, reason and invoice details"), validate_purchase, doc)
		else:
			from .scenarios import validate_invoice
			from .tax_setup import validate_invoice as validate_tax

			if doc.doctype == "Sales Invoice":
				from .retention import validate as validate_retention

				_guard(rep, _("Retention"), validate_retention, doc)
			_guard(rep, _("VAT rows and tax templates"), validate_tax, doc)
			_guard(rep, _("Invoice kind, dates, reason, references and customer address"), validate_invoice, doc)
	finally:
		doc.docstatus = original

	if phase1 or device.status != "Active":
		return _verdict(out, rep)

	# ---- build and sign the e-invoice in memory with the next counter
	icv, pih = frappe.db.get_value("Fatoora Device", device.name, ["icv", "last_invoice_hash"])
	from .zatca import rules, signer, ubl
	from .zatca.constants import INITIAL_PIH, INVOICE_TYPE_CODES

	holder = {}

	def build():
		holder["data"] = mapper.to_dict(doc, device, cint(icv) + 1, pih or INITIAL_PIH)

	if not _guard(rep, _("Buyer and seller data for the e-invoice"), build):
		return _verdict(out, rep)
	data = holder["data"]
	try:
		unsigned, totals = ubl.build_unsigned(data)
		token, _secret, key = device_credentials(device)
		signed = signer.sign(unsigned, totals, data, key, token)
		xml = signed["xml"]
		rep.add(OK, _("E-invoice built and signed"), _("UBL 2.1 XML, XAdES signature and QR code"))
	except Exception as exc:
		rep.add(ERROR, _("E-invoice built and signed"), f"{exc.__class__.__name__}: {exc}")
		return _verdict(out, rep)

	issues = rules.validate(xml)
	errs = [i for i in issues if i["level"] == "error"]
	warns = [i for i in issues if i["level"] != "error"]
	for i in errs:
		rep.add(ERROR, _("ZATCA business rule"), i["message"], code=i["code"])
	for i in warns:
		rep.add(WARN, _("ZATCA business rule"), i["message"], code=i["code"])
	if not issues:
		rep.add(OK, _("ZATCA business rules"), _("No rule broken"))
	mode = settings().get("local_validation") or "Block On Errors"
	if errs and mode != "Block On Errors":
		rep.add(WARN, _("Local validation"), _("Local validation is '{0}': this invoice would still be sent and ZATCA would likely reject it.").format(_(mode)))

	# ---- totals: what ZATCA receives against what ERPNext posts
	expected = abs(flt(doc.rounded_total)) if (flt(totals["rounding"]) and doc.get("rounded_total")) else abs(flt(doc.grand_total))
	diff = abs(flt(totals["payable"]) - expected)
	erp_vat = _erp_vat(doc) + float(sum(p["tax"] for p in totals["prepayments"]))
	vat_diff = flt(erp_vat - float(totals["tax_total"]), 2)
	if diff > 0.01:
		rep.add(WARN, _("Totals"), _("ERPNext amount due {0} differs from the e-invoice amount due {1}").format(expected, totals["payable"]))
	elif abs(vat_diff) > 0.01:
		rep.add(WARN, _("Totals"), _("VAT in ERPNext differs from the e-invoice VAT by {0}").format(vat_diff))
	else:
		rep.add(OK, _("Totals"), _("ERPNext and the e-invoice agree"))

	# ---- the device's chain: earlier invoices still waiting
	waiting = frappe.db.count("Fatoora Invoice", {"device": device.name, "status": ["in", ["Pending", "Failed", "Rejected"]]})
	if waiting:
		rep.add(WARN, _("Earlier invoices"), _("{0} earlier invoices of this device are not accepted yet (Pending, Failed or Rejected). Check the ZATCA Monitor.").format(waiting))

	standard = data["type"] == "standard"
	b2c_batch = not standard and (settings().get("b2c_mode") or "") == "Send In Batches"
	out["summary"].update(
		kind=_("Standard (B2B)") if standard else _("Simplified (B2C)"),
		document=_(SUBTYPE_LABEL[data["subtype"]]),
		type_code=INVOICE_TYPE_CODES[data["subtype"]],
		transaction_code=ubl.transaction_code(data["type"], data.get("flags")),
		next_icv=cint(icv) + 1,
		taxable=flt(totals["tax_exclusive"]), vat=flt(totals["tax_total"]), total=flt(totals["tax_inclusive"]),
		prepaid=flt(totals["prepaid"]), payable=flt(totals["payable"]), currency=data["currency"],
		on_submit=_("Cleared by ZATCA during submit; submit stops if ZATCA rejects it") if standard and cint(device.get("block_on_clearance_failure"))
		else _("Sent for clearance during submit") if standard
		else _("Reported in the next 10-minute batch (24-hour limit)") if b2c_batch
		else _("Reported right after submit (24-hour limit)"),
	)
	out["xml"] = xml
	out["accepted_before"] = bool(doc.get("fatoora_status") in FINAL_OK)
	return _verdict(out, rep)


def _data_checks(rep: Report, doc):
	from .ksa_data import address_errors, from_address_doc, is_saudi, party_id_error, reason_error, vat_error

	if doc.get("is_return") or doc.get("is_debit_note"):
		if doc.doctype == "POS Invoice" and not (doc.get("fatoora_reason") or "").strip():
			rep.add(INFO, _("Credit / debit note reason"), _("POS return: the reason from Fatoora Settings will be used"))
		else:
			err = reason_error(doc.get("fatoora_reason"))
			rep.add(ERROR if err else OK, _("Credit / debit note reason"), err or doc.get("fatoora_reason"))
	if doc.doctype == "Purchase Invoice":
		from .mapper import seller_from_supplier
		from .scenarios import seller_errors

		try:
			missing = seller_errors(seller_from_supplier(doc))
		except Exception as exc:
			missing = [str(exc)]
		rep.add(ERROR if missing else OK, _("Supplier (seller) details"), ", ".join(missing) if missing else None)
		return
	party = doc.get("customer")
	if not party:
		return
	cust = frappe.get_cached_doc("Customer", party)
	vat = (doc.get("tax_id") or cust.get("tax_id") or "").strip()
	addr = doc.get("customer_address") or cust.get("customer_primary_address")
	a = frappe.get_doc("Address", addr) if addr else None
	saudi = not a or is_saudi(a.country)
	from .ksa_data import INDIVIDUAL, customer_errors, infer_buyer_type

	btype = cust.get("fatoora_buyer_type") or infer_buyer_type(cust.get("customer_type"), vat, not saudi)
	problems = customer_errors(btype, vat, cust.get("fatoora_id_scheme"), cust.get("fatoora_id_number"))
	rep.add(ERROR if problems else OK, _("Customer type for ZATCA"),
		(_(btype) + ": " + "; ".join(problems)) if problems else _(btype) + ((" " + _("(not chosen on the customer yet)")) if not cust.get("fatoora_buyer_type") else ""))
	if btype != INDIVIDUAL and (doc.get("fatoora_invoice_type") or "Auto") == "Simplified":
		rep.add(WARN, _("Invoice type"), _("The customer is a {0} but this invoice is set to Simplified (B2C) by hand").format(_(btype)))
	if vat and saudi:
		err = vat_error(vat)
		rep.add(ERROR if err else OK, _("Customer VAT number"), err or vat)
	if cust.get("fatoora_id_number"):
		err = party_id_error(cust.get("fatoora_id_scheme") or "OTH", cust.fatoora_id_number)
		rep.add(ERROR if err else OK, _("Customer ID"), err or f"{cust.get('fatoora_id_scheme') or 'OTH'} {cust.fatoora_id_number}")
	if a and saudi:
		missing = address_errors(from_address_doc(a))
		rep.add(ERROR if missing else OK, _("Customer national address"),
			_("{0} needs: {1}").format(addr, ", ".join(missing)) if missing else addr)
	elif not a and vat:
		rep.add(ERROR, _("Customer national address"), _("A standard (B2B) invoice needs the customer's address"))


def _verdict(out, rep: Report) -> dict:
	seen, unique = set(), []
	for i in rep.items:  # the same problem found by two checks is shown once
		key = (i["status"], (i["detail"] or "").lower()[:160])
		if i["status"] == ERROR and i["detail"] and key in seen:
			continue
		seen.add(key)
		unique.append(i)
	rep.items[:] = unique
	out["errors"], out["warnings"] = len(rep.errors), len(rep.warnings)
	out["ready"] = out.get("applies", True) and not rep.errors
	out["checked_on"] = str(now_datetime())
	return out


@frappe.whitelist()
def check(doctype: str, name: str) -> dict:
	"""Check ZATCA for a saved draft. Read-only: nothing is saved or sent."""
	if doctype not in DOCTYPES:
		frappe.throw(_("Not an invoice"))
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("read")
	res = run(doc)
	frappe.db.rollback()  # belt and braces: a check never leaves anything behind
	return res


@frappe.whitelist()
def check_after_save(doctype: str, name: str) -> dict | None:
	"""Called by the form after a draft is saved, when 'Check ZATCA when a draft is saved' is on."""
	from .monitor import settings

	v = settings().get("check_on_save")
	if v not in (None, "") and not cint(v):
		return None
	res = check(doctype, name)
	res.pop("xml", None)
	return res
