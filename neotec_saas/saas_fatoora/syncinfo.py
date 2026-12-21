"""Why an invoice is not synced with ZATCA, saved where people look.

Every step that leaves an invoice not accepted writes a plain reason on the Fatoora Invoice
('Why Not Synced') and on the invoice itself ('ZATCA Message'), and every ZATCA error and warning
is kept in full. A Pending invoice that nobody has tried to send gets a live diagnosis when it is
opened: sending paused, the site's scheduler off, background sending not running, or simply
waiting for its turn.
"""

import frappe
from frappe import _
from frappe.utils import cint, get_datetime, now_datetime

ACCEPTED = ("Cleared", "Cleared with Warnings", "Reported", "Reported with Warnings")


# ------------------------------------------------------------------ pure
def messages_text(msgs: dict) -> str:
	"""All ZATCA errors and warnings, one per line, codes first."""
	lines = [f"ERROR {c} {m}".strip() for c, m in msgs.get("errors") or []]
	lines += [f"WARNING {c} {m}".strip() for c, m in msgs.get("warnings") or []]
	return "\n".join(lines)


def result_note(status: str, http: int, msgs: dict, error: str | None = None, retry_at=None) -> str:
	"""Plain reason after a send attempt (pure)."""
	errs, warns = msgs.get("errors") or [], msgs.get("warnings") or []
	first = lambda rows: "; ".join(f"{c} {m}".strip() for c, m in rows[:3])  # noqa: E731
	if status in ("Cleared", "Reported"):
		return _("Accepted by ZATCA ({0})").format(_(status))
	if status in ("Cleared with Warnings", "Reported with Warnings"):
		return _("Accepted by ZATCA with {0} warning(s): {1}").format(len(warns), first(warns))
	if status == "Rejected":
		return _("Rejected by ZATCA with {0} error(s): {1}. Fix the cause, then issue a credit note and a new invoice.").format(len(errs), first(errs))
	again = (" " + _("Next try at {0}.").format(str(retry_at)[:16])) if retry_at else ""
	if not http:
		return _("ZATCA could not be reached: {0}.{1}").format(error or _("no response"), again)
	if http in (401, 403):
		return _("ZATCA refused the device's credentials (HTTP {0}). Renew or reconnect the device.{1}").format(http, again)
	if http >= 500:
		return _("ZATCA's service had an error (HTTP {0}). It will be retried.{1}").format(http, again)
	detail = first(errs) or error or ""
	return (_("ZATCA answered HTTP {0}: {1}.").format(http, detail) if detail else _("ZATCA answered HTTP {0}.").format(http)) + again


def waiting_note(enabled: bool, scheduler_off: bool, minutes_since_run, minutes_waiting: float, batch: bool, simplified: bool) -> str:
	"""Why a Pending invoice that was never tried has not gone yet (pure)."""
	if not enabled:
		return _("Sending to ZATCA is paused in Fatoora Settings ('Send Invoices To ZATCA' is off).")
	if scheduler_off:
		return _("The site's background scheduler is off, so nothing is sent automatically. Turn the scheduler on for this site, or click 'Send to ZATCA again'.")
	if minutes_since_run is None and minutes_waiting > 15:
		return _("Background sending has never run on this site. Check that the scheduler and background workers are running, or click 'Send to ZATCA again'.")
	if minutes_since_run is not None and minutes_since_run > 25:
		return _("Background sending last ran {0} minutes ago, so the site's scheduler or workers seem stopped. Check them, or click 'Send to ZATCA again'.").format(int(minutes_since_run))
	if batch and simplified:
		return _("Waiting for the next 10-minute batch.")
	if minutes_waiting > 15:
		return _("Not sent yet although background sending is running. Open the Error Log for 'ZATCA', or click 'Send to ZATCA again' to see the reason.")
	return _("Queued: it is sent within a few minutes.")


# ------------------------------------------------------------------ site
def note(fi_name: str, text: str, ref_doctype: str | None = None, ref_name: str | None = None, **vals):
	"""Save the reason on the Fatoora Invoice and on the invoice, without touching 'modified'."""
	vals["sync_note"] = (text or "")[:1000]
	frappe.db.set_value("Fatoora Invoice", fi_name, vals, update_modified=False)
	if not ref_doctype:
		ref_doctype, ref_name = frappe.db.get_value("Fatoora Invoice", fi_name, ["reference_doctype", "reference_name"])
	if ref_doctype and ref_name and frappe.get_meta(ref_doctype).has_field("fatoora_message"):
		frappe.db.set_value(ref_doctype, ref_name, "fatoora_message", vals["sync_note"], update_modified=False)


def scheduler_off() -> bool:
	try:
		from frappe.utils.scheduler import is_scheduler_inactive

		return bool(is_scheduler_inactive())
	except Exception:
		try:
			from frappe.utils.scheduler import is_scheduler_disabled

			return bool(is_scheduler_disabled())
		except Exception:
			return False


def diagnose(fi) -> str | None:
	"""Live reason for a record that is not accepted, or None when it is."""
	if fi.status in ACCEPTED or fi.status == "Phase 1":
		return None
	if fi.status in ("Rejected", "Failed") or cint(fi.attempts):
		return fi.get("sync_note") or fi.get("last_message")
	from .monitor import enabled, settings

	s = settings()
	last_run = s.get("last_retry_run")
	since = (now_datetime() - get_datetime(last_run)).total_seconds() / 60 if last_run else None
	waiting = (now_datetime() - get_datetime(fi.creation)).total_seconds() / 60
	return waiting_note(enabled(), scheduler_off(), since, waiting, (s.get("b2c_mode") or "") == "Send In Batches", fi.invoice_kind == "Simplified")


@frappe.whitelist()
def why(fatoora_invoice: str) -> dict:
	"""Reason a record is not synced, refreshed and saved. Used by the forms."""
	fi = frappe.get_doc("Fatoora Invoice", fatoora_invoice)
	fi.check_permission("read")
	reason = diagnose(fi)
	if reason and reason != fi.get("sync_note"):
		note(fi.name, reason, fi.reference_doctype, fi.reference_name)
	return {"status": fi.status, "reason": reason, "messages": fi.get("zatca_messages"), "attempts": cint(fi.attempts),
		"next_attempt": fi.get("next_attempt")}


def refresh_waiting():
	"""Hourly: refresh the reason on every record that was never tried."""
	for name in frappe.get_all("Fatoora Invoice", filters={"status": "Pending", "attempts": 0}, pluck="name", limit=500):
		fi = frappe.get_doc("Fatoora Invoice", name)
		reason = diagnose(fi)
		if reason and reason != fi.get("sync_note"):
			note(name, reason, fi.reference_doctype, fi.reference_name)
