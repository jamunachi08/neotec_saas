"""ZATCA monitoring: API call log, health checks (invoice chain, certificates, queues),
alerts, daily summary and the data behind the ZATCA Monitor page.

Pure helpers (check_chain, aggregate_messages, hours_left, percentile) take plain data so
they can be tested without a bench.
"""

import json
from collections import Counter, defaultdict

import frappe
from frappe import _
from frappe.utils import add_days, add_to_date, cint, flt, get_datetime, getdate, now_datetime, nowdate

from .zatca.api_client import interpret, messages

ACCEPTED = ("Cleared", "Cleared with Warnings", "Reported", "Reported with Warnings")
WARN = ("Cleared with Warnings", "Reported with Warnings")
OPEN = ("Pending", "Failed")
VIEW_ROLES = {"System Manager", "Fatoora Manager", "Fatoora User", "Accounts Manager"}
OTHER_ZATCA_APPS = ("neotec_zatca", "zatca_erpgulf", "ksa_compliance", "neozatca", "zatca", "ksa_einvoice", "erpnext_zatca", "zatca_integration")


# ------------------------------------------------------------------ pure helpers
def check_chain(rows: list, device_icv: int | None = None, device_pih: str | None = None) -> list:
	"""rows: [{name, icv, pih, invoice_hash}] for one device, any order. Returns problems."""
	rows = sorted([r for r in rows if cint(r.get("icv")) > 0], key=lambda r: cint(r["icv"]))
	out, prev = [], None
	seen = Counter(cint(r["icv"]) for r in rows)
	for icv, n in seen.items():
		if n > 1:
			out.append({"type": "duplicate_icv", "icv": icv, "message": f"ICV {icv} used {n} times"})
	for r in rows:
		if prev:
			gap = cint(r["icv"]) - cint(prev["icv"])
			if gap > 1:
				out.append({"type": "gap", "icv": cint(prev["icv"]) + 1, "message": f"ICV {cint(prev['icv']) + 1} to {cint(r['icv']) - 1} missing"})
			elif gap == 1 and (r.get("pih") or "") != (prev.get("invoice_hash") or ""):
				out.append({"type": "pih_mismatch", "icv": cint(r["icv"]), "name": r.get("name"),
					"message": f"{r.get('name')} (ICV {r['icv']}) does not point to the hash of ICV {prev['icv']}"})
		prev = r
	if rows and device_icv is not None and cint(device_icv) != cint(rows[-1]["icv"]):
		out.append({"type": "counter", "icv": cint(device_icv), "message": f"Device counter is {device_icv}, last invoice has ICV {rows[-1]['icv']}"})
	if rows and device_pih and device_pih != (rows[-1].get("invoice_hash") or ""):
		out.append({"type": "device_pih", "icv": cint(rows[-1]["icv"]), "message": "Device's previous-invoice hash does not match the last invoice"})
	return out


def aggregate_messages(responses: list) -> list:
	"""responses: [(record_name, reference_name, zatca_response_json, when)] -> grouped errors/warnings."""
	agg = {}
	for name, ref, raw, when in responses:
		try:
			body = (json.loads(raw or "{}") or {}).get("body") or {}
		except Exception:
			continue
		m = messages(body)
		for kind, items in (("Error", m["errors"]), ("Warning", m["warnings"])):
			for code, msg in items:
				key = (kind, code, msg[:240])
				a = agg.setdefault(key, {"type": kind, "code": code, "message": msg[:240], "count": 0, "last_seen": None, "sample": ref or name, "record": name})
				a["count"] += 1
				if when and (not a["last_seen"] or str(when) > str(a["last_seen"])):
					a["last_seen"], a["sample"], a["record"] = str(when), ref or name, name
	return sorted(agg.values(), key=lambda a: (-a["count"], a["type"]))


def hours_left(deadline, now) -> float:
	return round((get_datetime(deadline) - get_datetime(now)).total_seconds() / 3600, 1)


def percentile(values: list, pct: float) -> int:
	if not values:
		return 0
	v = sorted(values)
	k = min(len(v) - 1, max(0, int(round(pct / 100 * (len(v) - 1)))))
	return int(v[k])


def result_for(operation: str, code: int, data, error) -> str:
	if error or not code:
		return "Network Error"
	if operation == "Clearance":
		return interpret(code, data or {}, "clearance")
	if operation == "Reporting":
		return interpret(code, data or {}, "reporting")
	if operation == "Compliance Check":
		return interpret(code, data or {}, "compliance")
	return "OK" if code in (200, 202) else f"HTTP {code}"


# ------------------------------------------------------------------ settings / access
def settings():
	try:
		return frappe.get_cached_doc("Fatoora Settings")
	except Exception:
		return frappe._dict(enabled=1, log_api_calls=1, alert_after_hours=6, notify_on_rejection=1, certificate_alert_days=30,
			api_log_retention_days=90, slow_call_seconds=10, daily_digest=1)


def enabled() -> bool:
	s = settings()
	return s.enabled is None or bool(cint(s.enabled))


def _check_view():
	if not VIEW_ROLES & set(frappe.get_roles()):
		frappe.throw(_("Not permitted"), frappe.PermissionError)


def _check_manage():
	if not {"System Manager", "Fatoora Manager"} & set(frappe.get_roles()):
		frappe.throw(_("Not permitted"), frappe.PermissionError)


def other_zatca_apps() -> list:
	return [a for a in frappe.get_installed_apps() if a in OTHER_ZATCA_APPS]


# ------------------------------------------------------------------ API log
def api_logger(device, fi=None):
	"""Callback for ZatcaClient: one Fatoora API Log row per request."""
	s = settings()

	def log(operation, code, data, ms, error):
		m = messages(data or {})
		row = {
			"doctype": "Fatoora API Log", "timestamp": now_datetime(), "operation": operation,
			"result": result_for(operation, code, data, error), "http_status": cint(code), "duration_ms": cint(ms),
			"device": device.name, "company": device.company, "environment": device.environment,
			"fatoora_invoice": fi.name if fi else None,
			"reference_doctype": fi.reference_doctype if fi else None, "reference_name": fi.reference_name if fi else None,
			"error_count": len(m["errors"]), "warning_count": len(m["warnings"]),
			"messages": "\n".join(f"{c} {t}".strip() for c, t in (m["errors"] + m["warnings"])[:10])[:2000] or None,
			"network_error": (error or "")[:1000] or None,
			"response": json.dumps(data, ensure_ascii=False)[:20000] if data else None,
		}
		frappe.local.fatoora_last_call = row
		if cint(s.log_api_calls if s.log_api_calls is not None else 1):
			frappe.get_doc(row).insert(ignore_permissions=True)

	return log


def record_after_rollback(row: dict):
	"""Background job: keep the API log of a call whose invoice submit was rolled back
	(blocked clearance), so the monitor still shows the failed attempt."""
	row = dict(row)
	row["doctype"] = "Fatoora API Log"
	row["fatoora_invoice"] = None
	row["messages"] = ((row.get("messages") or "") + "\n" + _("Invoice was not submitted (clearance failed and submit is blocked)")).strip()
	frappe.get_doc(row).insert(ignore_permissions=True)


def purge_api_logs():
	days = cint(settings().api_log_retention_days) or 90
	cutoff = add_days(nowdate(), -days)
	frappe.db.delete("Fatoora API Log", {"timestamp": ["<", cutoff]})
	frappe.db.commit()


# ------------------------------------------------------------------ recipients + alerts
def recipients(extra_field="alert_recipients") -> list:
	users = {
		r.parent for r in frappe.get_all("Has Role", filters={"role": "Fatoora Manager", "parenttype": "User"}, fields=["parent"])
		if r.parent not in ("Administrator", "Guest")
	}
	out = [u for u in users if frappe.db.get_value("User", u, "enabled")]
	extra = settings().get(extra_field) or ""
	out += [e.strip() for e in extra.replace(";", ",").split(",") if "@" in e]
	if not out:
		out = [
			r.parent for r in frappe.get_all("Has Role", filters={"role": "System Manager", "parenttype": "User"}, fields=["parent"])
			if r.parent not in ("Administrator", "Guest") and frappe.db.get_value("User", r.parent, "enabled")
		]
	return sorted(set(out))


def _notify(subject, message, key=None, ttl=86400, extra_field="alert_recipients"):
	if key and frappe.cache.get_value(f"fatoora_alert:{key}"):
		return False
	to = recipients(extra_field)
	if to:
		frappe.sendmail(recipients=to, subject=subject, message=message, delayed=False if frappe.flags.in_test else True)
		for u in to:
			if frappe.db.exists("User", u):
				try:
					frappe.get_doc({"doctype": "Notification Log", "for_user": u, "subject": subject, "type": "Alert",
						"document_type": "Fatoora Settings", "document_name": "Fatoora Settings", "email_content": message}).insert(ignore_permissions=True)
				except Exception:
					pass
	if key:
		frappe.cache.set_value(f"fatoora_alert:{key}", 1, expires_in_sec=ttl)
	return True


def on_rejected(fi_name: str):
	if not cint(settings().notify_on_rejection if settings().notify_on_rejection is not None else 1):
		return
	fi = frappe.db.get_value("Fatoora Invoice", fi_name, ["name", "reference_doctype", "reference_name", "company", "invoice_kind", "last_message"], as_dict=True)
	if not fi:
		return
	link = frappe.utils.get_url_to_form(fi.reference_doctype, fi.reference_name)
	_notify(
		_("ZATCA rejected invoice {0}").format(fi.reference_name),
		_("ZATCA rejected {0} ({1}, {2}).").format(f'<a href="{link}">{frappe.utils.escape_html(fi.reference_name)}</a>', fi.company, _(fi.invoice_kind))
		+ (f"<br><br><b>{_('Reason')}:</b> {frappe.utils.escape_html(fi.last_message or '')}" if fi.last_message else "")
		+ "<br><br>" + _("Fix the data and issue a new invoice, or a credit note if it was already delivered."),
		key=f"rej:{fi.name}",
	)


def alert_overdue():
	"""Hourly: invoices not accepted after the configured hours, and B2C invoices close to or past
	the 24-hour reporting deadline. One email per invoice per day."""
	s = settings()
	hours = cint(s.alert_after_hours) or 6
	now = now_datetime()
	rows = frappe.get_all(
		"Fatoora Invoice",
		filters={"status": ["in", ["Pending", "Failed", "Rejected"]], "creation": ["<", add_to_date(now, hours=-hours)]},
		fields=["name", "reference_name", "company", "status", "invoice_kind", "report_deadline", "creation", "last_message"],
		order_by="creation asc", limit=300,
	)
	fresh = [r for r in rows if not frappe.cache.get_value(f"fatoora_alert:due:{r.name}")]
	if not fresh:
		return
	def line(r):
		left = hours_left(r.report_deadline, now) if r.report_deadline else None
		due = ""
		if left is not None:
			due = f" - <b style='color:#b91c1c'>{_('deadline passed')}</b>" if left < 0 else f" - {_('{0} hours left to report').format(left)}"
		return f"<li>{frappe.utils.escape_html(r.reference_name)} ({r.company}) - {_(r.status)}, {_(r.invoice_kind)}{due}" + (
			f"<br><small>{frappe.utils.escape_html((r.last_message or '')[:200])}</small>" if r.last_message else "") + "</li>"
	_notify(
		_("{0} invoices are not yet accepted by ZATCA").format(len(fresh)),
		_("These invoices need attention. Open ZATCA Monitor for details and to resend:") + f"<ul>{''.join(line(r) for r in fresh)}</ul>",
	)
	for r in fresh:
		frappe.cache.set_value(f"fatoora_alert:due:{r.name}", 1, expires_in_sec=86400)


# ------------------------------------------------------------------ health check
def device_health(d, now=None) -> dict:
	now = now or now_datetime()
	rows = frappe.get_all(
		"Fatoora Invoice", filters={"device": d.name, "icv": [">", 0]}, fields=["name", "icv", "pih", "invoice_hash"],
		order_by="icv desc", limit=1000,
	)
	problems = check_chain(rows, d.icv, d.last_invoice_hash) if d.phase.startswith("Phase 2") and d.status == "Active" else []
	cert_days = (get_datetime(d.certificate_expiry) - now).days if d.certificate_expiry else None
	issues = [p["message"] for p in problems]
	level = "Critical" if problems else "Healthy"
	if d.phase.startswith("Phase 2"):
		if d.status != "Active":
			issues.append(_("Not connected to ZATCA ({0})").format(_(d.status)))
			level = "Critical"
		if cert_days is not None and cert_days < 0:
			issues.append(_("Certificate expired"))
			level = "Critical"
		elif cert_days is not None and cert_days <= cint(settings().certificate_alert_days or 30):
			issues.append(_("Certificate expires in {0} days").format(cert_days))
			level = "Attention" if level == "Healthy" else level
		if d.environment != "Production":
			issues.append(_("Not on the Production environment ({0})").format(_(d.environment)))
			level = "Attention" if level == "Healthy" else level
	if d.cr_expiry and (getdate(d.cr_expiry) - getdate(now)).days <= 30:
		issues.append(_("Commercial Registration expires on {0}").format(d.cr_expiry))
		level = "Attention" if level == "Healthy" else level
	from .tax_setup import company_issues

	tax = _tax_cache().get(d.company)
	if tax is None:
		tax = _tax_cache()[d.company] = company_issues(d.company)
	tax_errors = [t for t in tax if t["level"] == "error"]
	if tax_errors:
		issues.append(_("{0} tax template problems would send wrong VAT to ZATCA (see Tax templates on the monitor)").format(len(tax_errors)))
		level = "Critical"
	elif tax:
		issues.append(_("{0} tax template warnings").format(len(tax)))
		level = "Attention" if level == "Healthy" else level
	overdue = frappe.db.count("Fatoora Invoice", {"device": d.name, "status": ["in", ["Pending", "Failed"]], "report_deadline": ["<", now]})
	if overdue:
		issues.append(_("{0} simplified invoices passed the 24-hour reporting deadline").format(overdue))
		level = "Critical"
	return {"device": d.name, "level": level, "issues": issues, "chain_problems": problems[:20], "cert_days": cert_days, "checked": str(now)}


def _tax_cache() -> dict:
	c = getattr(frappe.local, "fatoora_tax_issues", None)
	if c is None:
		c = frappe.local.fatoora_tax_issues = {}
	return c


def site_checks() -> dict:
	"""Settings that make ZATCA data differ from ERPNext, and duplicated invoice identifiers."""
	issues, level = [], "Healthy"
	meta = frappe.get_meta("Accounts Settings")
	for f in ("round_row_wise_tax", "round_row_wise_tax_amount"):
		if meta.has_field(f) and cint(frappe.db.get_single_value("Accounts Settings", f)):
			issues.append(_("Accounts Settings rounds tax row-wise. ZATCA rounds VAT once on the total, so printed VAT can differ from the e-invoice. Untick it."))
			level = "Attention"
			break
	dups = duplicate_uuids()
	if dups:
		issues.append(_("{0} UUIDs are used by more than one ZATCA record").format(len(dups)))
		level = "Critical"
	from neotec_saas.saas_fatoora.install import other_zatca_apps

	others = other_zatca_apps()
	if others:
		issues.append(_("Another e-invoicing app is installed: {0}. Neotec Fatoora ignores its fields and QR, but it may still add its own QR or checks to invoices. Turn off its ZATCA features or uninstall it.").format(", ".join(others)))
		level = "Attention" if level == "Healthy" else level
	from .xml_store import is_damaged

	damaged = [r.name for r in frappe.get_all("Fatoora Invoice", filters={"signed_xml": ["like", "%&lt;Invoice%"]}, fields=["name", "signed_xml"], limit=20)
		if is_damaged(r.signed_xml)]
	if damaged:
		issues.append(_("{0} ZATCA records have damaged XML; they are restored automatically when sent: {1}").format(len(damaged), ", ".join(damaged[:5])))
		level = "Attention" if level == "Healthy" else level
	s = settings()
	from .tax_setup import input_vat_accounts

	no_input = [c for c in frappe.get_all("Fatoora Device", pluck="company", distinct=True) if not input_vat_accounts(c)]
	if no_input:
		issues.append(_("No input VAT accounts listed for {0}. List them in Fatoora Settings (type Input) for the VAT return and self-billing.").format(", ".join(sorted(set(no_input)))))
		level = "Attention" if level == "Healthy" else level
	has_adv = frappe.get_meta("Sales Invoice").has_field("fatoora_is_prepayment") and frappe.db.exists(
		"Sales Invoice", {"fatoora_is_prepayment": 1, "docstatus": 1})
	if has_adv:
		if not s.get("prepayment_item"):
			issues.append(_("Advance payment invoices exist but no Advance Payment Item is set in Fatoora Settings"))
			level = "Attention" if level == "Healthy" else level
	return {"issues": issues, "level": level}


def duplicate_uuids() -> list:
	return frappe.db.sql(
		"""select uuid, count(*) n, group_concat(name) names from `tabFatoora Invoice`
		where ifnull(uuid, '') != '' group by uuid having count(*) > 1 limit 50""", as_dict=True)


@frappe.whitelist()
def health_check(notify: int = 1):
	"""Hourly (and on demand): chain integrity, certificates, environment and deadlines per device."""
	if frappe.session.user != "Administrator" and not frappe.flags.in_scheduler:
		_check_manage()
	now = now_datetime()
	results = []
	for d in frappe.get_all("Fatoora Device", fields=["name", "company", "phase", "status", "environment", "icv", "last_invoice_hash", "certificate_expiry", "cr_expiry"]):
		try:
			results.append(device_health(d, now))
		except Exception:
			frappe.log_error(title=f"ZATCA health check failed for {d.name}")
	site = site_checks()
	if site["issues"] and results:
		results.append({"device": _("Site"), "level": site["level"], "issues": site["issues"], "chain_problems": [], "cert_days": None, "checked": str(now)})
	order = {"Healthy": 0, "Attention": 1, "Critical": 2}
	overall = max((r["level"] for r in results), key=lambda x: order[x], default="Healthy") if results else "Not Checked"
	frappe.db.set_single_value("Fatoora Settings", {
		"health_status": overall, "last_health_check": now, "health_summary": json.dumps(results, ensure_ascii=False, default=str)[:60000],
		"other_zatca_apps": ", ".join(other_zatca_apps()) or None,
	})
	frappe.clear_document_cache("Fatoora Settings", "Fatoora Settings")
	if cint(notify):
		for r in results:
			if r["level"] == "Critical":
				_notify(
					_("ZATCA device {0} needs attention").format(r["device"]),
					"<ul>" + "".join(f"<li>{frappe.utils.escape_html(i)}</li>" for i in r["issues"]) + "</ul>",
					key=f"health:{r['device']}:{len(r['issues'])}",
				)
	frappe.db.commit()
	return {"status": overall, "devices": results}


# ------------------------------------------------------------------ dashboard data
def _period(from_date, to_date):
	to_date = getdate(to_date or nowdate())
	from_date = getdate(from_date or add_days(to_date, -29))
	if (to_date - from_date).days > 366:
		frappe.throw(_("Choose a period of one year or less"))
	return from_date, to_date


def _companies(company):
	if company:
		frappe.has_permission("Company", "read", company, throw=True)
		return [company]
	return frappe.get_all("Fatoora Device", pluck="company", distinct=True) or frappe.get_all("Company", pluck="name")


@frappe.whitelist()
def overview(company: str | None = None, from_date: str | None = None, to_date: str | None = None):
	_check_view()
	f, t = _period(from_date, to_date)
	comps = _companies(company)
	now = now_datetime()
	cond, args = "fi.company in %(c)s and ifnull(fi.posting_date, date(fi.creation)) between %(f)s and %(t)s", {"c": comps, "f": f, "t": t}

	# KPIs
	by_status = {r.status: r for r in frappe.db.sql(
		f"select fi.status, count(*) n, sum(case when fi.invoice_subtype='Credit Note' then -fi.vat_total else fi.vat_total end) vat "
		f"from `tabFatoora Invoice` fi where {cond} group by fi.status", args, as_dict=True)}
	n = lambda *st: sum(cint(by_status[s].n) for s in st if s in by_status)
	total = sum(cint(r.n) for r in by_status.values())
	phase2 = total - n("Phase 1")
	accepted = n(*ACCEPTED)
	kpis = {
		"total": total, "phase1": n("Phase 1"), "cleared": n("Cleared", "Cleared with Warnings"), "reported": n("Reported", "Reported with Warnings"),
		"warnings": n(*WARN), "rejected": n("Rejected"), "pending": n("Pending"), "failed": n("Failed"),
		"acceptance_rate": round(100 * accepted / phase2, 1) if phase2 else None,
		"vat_accepted": flt(sum(flt(by_status[s].vat) for s in ACCEPTED if s in by_status), 2),
	}

	# daily trend
	trend = defaultdict(lambda: {"accepted": 0, "warnings": 0, "rejected": 0, "open": 0})
	for r in frappe.db.sql(
		f"select ifnull(fi.posting_date, date(fi.creation)) d, fi.status, count(*) n from `tabFatoora Invoice` fi where {cond} group by d, fi.status",
		args, as_dict=True):
		b = "warnings" if r.status in WARN else "accepted" if r.status in ACCEPTED else "rejected" if r.status == "Rejected" else "open" if r.status in OPEN else None
		if b:
			trend[str(r.d)][b] += cint(r.n)
	days = [str(add_days(f, i)) for i in range((t - f).days + 1)][-62:]
	trend_out = {"labels": days, **{k: [trend[d][k] for d in days] for k in ("accepted", "warnings", "rejected", "open")}}

	# 24-hour reporting deadline (all open simplified invoices, whatever their date)
	deadline = []
	for r in frappe.get_all(
		"Fatoora Invoice",
		filters={"company": ["in", comps], "invoice_kind": "Simplified", "status": ["in", ["Pending", "Failed", "Rejected"]]},
		fields=["name", "reference_doctype", "reference_name", "company", "status", "report_deadline", "issued_on", "creation", "attempts", "last_message"],
		order_by="creation asc", limit=200,
	):
		dl = r.report_deadline or add_to_date(r.issued_on or r.creation, hours=24)
		r["hours_left"] = hours_left(dl, now)
		deadline.append(r)
	b2b_open = frappe.get_all(
		"Fatoora Invoice", filters={"company": ["in", comps], "invoice_kind": "Standard", "status": ["in", ["Pending", "Failed", "Rejected"]]},
		fields=["name", "reference_doctype", "reference_name", "company", "status", "creation", "attempts", "last_message"], order_by="creation asc", limit=100,
	)

	# errors and warnings
	resp = frappe.db.sql(
		f"select fi.name, fi.reference_name, fi.zatca_response, fi.modified from `tabFatoora Invoice` fi "
		f"where {cond} and (fi.status in ('Rejected','Cleared with Warnings','Reported with Warnings','Failed') or ifnull(fi.error_count,0) > 0) "
		f"order by fi.modified desc limit 3000", args)
	errors = aggregate_messages(resp)[:15]

	# devices
	health = {}
	try:
		health = {h["device"]: h for h in json.loads(settings().health_summary or "[]")}
	except Exception:
		pass
	devices = []
	for d in frappe.get_all("Fatoora Device", filters={"company": ["in", comps]},
		fields=["name", "device_name", "company", "pos_profile", "phase", "environment", "status", "icv", "certificate_expiry", "cr_expiry",
			"last_success", "last_failure", "onboarded_on"]):
		d["queue"] = frappe.db.count("Fatoora Invoice", {"device": d.name, "status": ["in", ["Pending", "Failed"]]})
		d["rejected_7d"] = frappe.db.count("Fatoora Invoice", {"device": d.name, "status": "Rejected", "creation": [">", add_days(now, -7)]})
		d["today"] = frappe.db.count("Fatoora Invoice", {"device": d.name, "posting_date": nowdate()})
		d["cert_days"] = (get_datetime(d.certificate_expiry) - now).days if d.certificate_expiry else None
		h = health.get(d.name) or {}
		d["level"], d["issues"] = h.get("level"), h.get("issues") or []
		devices.append(d)

	# invoices in ERPNext with no ZATCA record
	missing, missing_count = _missing(comps, f, t)

	# ERPNext VAT vs ZATCA VAT
	recon = reconciliation(comps, f, t)

	# signed but cancelled in ERPNext
	cancelled = []
	for dt in ("Sales Invoice", "POS Invoice"):
		if not frappe.db.exists("DocType", dt):
			continue
		cancelled += frappe.db.sql(
			f"""select fi.name, fi.reference_doctype, fi.reference_name, fi.status, fi.company from `tabFatoora Invoice` fi
			join `tab{dt}` si on si.name = fi.reference_name and fi.reference_doctype = %(dt)s
			where si.docstatus = 2 and {cond} limit 50""", dict(args, dt=dt), as_dict=True)

	# API health, last 24 hours
	logs = frappe.get_all("Fatoora API Log", filters={"timestamp": [">", add_to_date(now, hours=-24)], "company": ["in", comps]},
		fields=["result", "duration_ms", "timestamp", "operation", "http_status", "network_error"], order_by="timestamp desc", limit=5000)
	good = {"OK", "Passed", *ACCEPTED, "Duplicate"}
	ms = [cint(x.duration_ms) for x in logs if x.duration_ms]
	slow = cint(settings().slow_call_seconds or 10) * 1000
	failures = [x for x in logs if x.result not in good]
	api = {
		"calls": len(logs), "failures": len(failures), "network_errors": sum(1 for x in logs if x.result == "Network Error"),
		"avg_ms": int(sum(ms) / len(ms)) if ms else 0, "p95_ms": percentile(ms, 95), "slow": sum(1 for v in ms if v > slow),
		"last_call": str(logs[0].timestamp) if logs else None,
		"last_failure": {k: str(v) for k, v in failures[0].items()} if failures else None,
		"by_operation": dict(Counter(x.operation for x in logs)),
	}

	recent = frappe.get_all("Fatoora Invoice", filters={"company": ["in", comps]},
		fields=["name", "reference_doctype", "reference_name", "status", "invoice_kind", "invoice_subtype", "grand_total", "vat_total",
			"modified", "attempts", "response_ms", "last_message"], order_by="modified desc", limit=15)

	from .tax_setup import company_issues

	tax_setup = []
	for c in comps:
		if frappe.db.exists("Fatoora Device", {"company": c}):
			tax_setup += [dict(x, company=c) for x in company_issues(c)]

	vat_diff = frappe.get_all("Fatoora Invoice",
		filters={"company": ["in", comps], "vat_difference": ["not between", [-0.01, 0.01]], "creation": [">=", f]},
		fields=["name", "reference_doctype", "reference_name", "vat_difference", "vat_total", "status"], order_by="creation desc", limit=50)
	local_warn = frappe.db.count("Fatoora Invoice", {"company": ["in", comps], "local_warnings": ["is", "set"], "creation": [">=", f]})
	kinds = {r.k: r.n for r in frappe.db.sql(
		f"select concat(ifnull(fi.invoice_subtype,''), ' ', ifnull(fi.transaction_code,'')) k, count(*) n from `tabFatoora Invoice` fi where {cond} group by k",
		args, as_dict=True)}

	s = settings()
	return {
		"vat_diff": vat_diff, "local_warnings": local_warn, "duplicates": duplicate_uuids(), "kinds": kinds,
		"tax_setup": tax_setup,
		"period": [str(f), str(t)], "companies": comps, "kpis": kpis, "trend": trend_out, "deadline": deadline, "b2b_open": b2b_open,
		"errors": errors, "devices": devices, "missing": missing, "missing_count": missing_count, "reconciliation": recon,
		"cancelled": cancelled, "api": api, "recent": recent,
		"health": {"status": s.health_status, "checked": str(s.last_health_check or ""), "other_apps": other_zatca_apps()},
		"enabled": enabled(), "now": str(now),
	}


def _missing(comps, f, t, limit=50):
	"""Submitted invoices with no ZATCA record, after the company's first device was created."""
	start = {r.company: r.c for r in frappe.db.sql(
		"select company, min(creation) c from `tabFatoora Device` group by company", as_dict=True)}
	rows, count = [], 0
	for dt in ("Sales Invoice", "POS Invoice", "Purchase Invoice"):
		if not frappe.db.exists("DocType", dt) or not frappe.get_meta(dt).has_field("fatoora_status"):
			continue
		extra = "and ifnull(si.is_consolidated, 0) = 0" if frappe.get_meta(dt).has_field("is_consolidated") else ""
		if frappe.get_meta(dt).has_field("fatoora_pmm"):
			extra += " and ifnull(si.fatoora_pmm, 0) = 0"
		party = "si.customer"
		if dt == "Purchase Invoice":
			extra += " and ifnull(si.fatoora_self_billed, 0) = 1"
			party = "si.supplier as customer"
		for c in comps:
			if c not in start:
				continue
			q = f"""from `tab{dt}` si where si.docstatus = 1 and si.company = %(c)s and si.posting_date between %(f)s and %(t)s
				and ifnull(si.fatoora_status, '') = '' and si.creation >= %(s)s {extra}"""
			a = {"c": c, "f": f, "t": t, "s": start[c]}
			count += cint(frappe.db.sql(f"select count(*) {q}", a)[0][0])
			rows += frappe.db.sql(
				f"select %(dt)s as doctype, si.name, si.company, si.posting_date, si.grand_total, {party} {q} order by si.posting_date desc limit {limit}",
				dict(a, dt=dt), as_dict=True)
	return rows[:limit], count


def reconciliation(comps, f, t) -> list:
	out = []
	for c in comps:
		erp_vat, erp_n = 0.0, 0
		for dt in ("Sales Invoice", "POS Invoice"):
			if not frappe.db.exists("DocType", dt):
				continue
			extra = "and ifnull(is_consolidated, 0) = 0" if frappe.get_meta(dt).has_field("is_consolidated") else ""
			if frappe.get_meta(dt).has_field("fatoora_pmm"):
				extra += " and ifnull(fatoora_pmm, 0) = 0"
			v = frappe.db.sql(
				f"select count(*), sum(base_total_taxes_and_charges) from `tab{dt}` where docstatus = 1 and company = %s and posting_date between %s and %s {extra}",
				(c, f, t))[0]
			erp_n += cint(v[0])
			erp_vat += flt(v[1])
		z = frappe.db.sql(
			"""select
				sum(case when status in %(acc)s then (case when invoice_subtype='Credit Note' then -vat_total else vat_total end) else 0 end),
				sum(case when status in ('Pending','Failed') then (case when invoice_subtype='Credit Note' then -vat_total else vat_total end) else 0 end),
				sum(case when status = 'Rejected' then (case when invoice_subtype='Credit Note' then -vat_total else vat_total end) else 0 end),
				sum(case when status = 'Phase 1' then (case when invoice_subtype='Credit Note' then -vat_total else vat_total end) else 0 end),
				count(*)
			from `tabFatoora Invoice` where company = %(c)s and ifnull(posting_date, date(creation)) between %(f)s and %(t)s""",
			{"acc": ACCEPTED, "c": c, "f": f, "t": t})[0]
		acc, pend, rej, p1, zn = flt(z[0]), flt(z[1]), flt(z[2]), flt(z[3]), cint(z[4])
		out.append({
			"company": c, "erp_invoices": erp_n, "erp_vat": flt(erp_vat, 2), "zatca_records": zn,
			"vat_accepted": flt(acc, 2), "vat_pending": flt(pend, 2), "vat_rejected": flt(rej, 2), "vat_phase1": flt(p1, 2),
			"difference": flt(erp_vat - acc - pend - p1, 2),
		})
	return out


@frappe.whitelist(methods=["POST"])
def resend(names: str | list):
	"""Resend selected (or all open) invoices, oldest first so the chain order is kept."""
	_check_manage()
	from .events import send

	names = json.loads(names) if isinstance(names, str) else names
	if names == ["__all_open__"]:
		names = frappe.get_all("Fatoora Invoice", filters={"status": ["in", ["Pending", "Failed"]]}, pluck="name", order_by="icv asc", limit=500)
	else:
		names = frappe.get_all("Fatoora Invoice", filters={"name": ["in", names or [""]]}, pluck="name", order_by="icv asc")
	out = Counter()
	for nm in names:
		try:
			out[send(nm)] += 1
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			out["Error"] += 1
			frappe.log_error(title=f"ZATCA resend failed {nm}")
	return dict(out)


# ------------------------------------------------------------------ daily summary
def daily_digest():
	s = settings()
	if s.daily_digest is not None and not cint(s.daily_digest):
		return
	y = add_days(nowdate(), -1)
	comps = frappe.get_all("Fatoora Device", pluck="company", distinct=True)
	if not comps:
		return
	data = _overview_system(y)
	k = data["kpis"]
	if not k["total"] and not data["deadline"] and not data["missing_count"]:
		return
	h = frappe.utils.escape_html
	rows = "".join(
		f"<tr><td>{h(r['company'])}</td><td style='text-align:right'>{r['erp_vat']:,.2f}</td><td style='text-align:right'>{r['vat_accepted']:,.2f}</td>"
		f"<td style='text-align:right;color:{'#b91c1c' if abs(r['difference']) > 0.05 else 'inherit'}'>{r['difference']:,.2f}</td></tr>"
		for r in data["reconciliation"])
	overdue = sum(1 for r in data["deadline"] if r["hours_left"] < 0)
	ar = (
		f"<div dir='rtl' style='font-family:Tahoma,Arial'><h3>ملخص الفوترة الإلكترونية ليوم {y}</h3>"
		f"<p>الفواتير: {k['total']} · المقبولة: {k['cleared'] + k['reported']} · بتحذيرات: {k['warnings']} · المرفوضة: {k['rejected']} · قيد الإرسال: {k['pending'] + k['failed']}"
		f" · فواتير بدون سجل زاتكا: {data['missing_count']} · تجاوزت مهلة 24 ساعة: {overdue}</p></div>"
	)
	en = (
		f"<div style='font-family:Arial'><h3>ZATCA summary for {y}</h3>"
		f"<p>Invoices: {k['total']} · Accepted: {k['cleared'] + k['reported']} · With warnings: {k['warnings']} · Rejected: {k['rejected']} · "
		f"Waiting: {k['pending'] + k['failed']} · Invoices with no ZATCA record: {data['missing_count']} · Past the 24-hour deadline: {overdue}</p>"
		f"<table border='1' cellpadding='6' style='border-collapse:collapse'><tr><th>Company</th><th>VAT in ERPNext</th><th>VAT accepted by ZATCA</th><th>Difference</th></tr>{rows}</table>"
		f"<p>Health: {h(data['health']['status'] or '')}</p>"
		+ (f"<p>Top issue: {h(data['errors'][0]['code'])} {h(data['errors'][0]['message'])} ({data['errors'][0]['count']})</p>" if data["errors"] else "")
		+ f"<p><a href='{frappe.utils.get_url('/app/zatca-monitor')}'>Open ZATCA Monitor</a></p></div>"
	)
	_notify(f"ZATCA {y}: {k['cleared'] + k['reported']}/{k['total'] - k['phase1']} accepted, {k['rejected']} rejected", ar + "<hr>" + en,
		key=f"digest:{y}", extra_field="digest_recipients")


def _overview_system(day):
	user = frappe.session.user
	frappe.set_user("Administrator")
	try:
		return overview(None, day, day)
	finally:
		frappe.set_user(user)
