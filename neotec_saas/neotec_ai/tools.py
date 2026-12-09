"""Tools the Neotec AI agents can call. Every tool runs as the signed-in user with their normal
permissions; nothing here writes to the database except confirm_draft (after the user clicks)."""

import json
import re

import frappe
from frappe import _
from frappe.utils import add_days, add_months, flt, get_first_day, get_last_day, getdate, nowdate, strip_html

MAX_ROWS = 50
FIELD_RE = re.compile(r"^[a-z_][a-z0-9_]{0,63}$")
STANDARD_FIELDS = {"name", "creation", "modified", "owner", "docstatus", "modified_by"}
SECRET_HINTS = ("password", "secret", "token", "api_key", "_enc", "private_key", "otp", "sid")
HIDDEN_TYPES = {"Password", "Attach", "Attach Image", "Signature", "Code", "HTML Editor", "Geolocation", "Section Break",
	"Column Break", "Tab Break", "HTML", "Button", "Table", "Table MultiSelect", "Fold", "Heading", "Image"}
BLOCKED_DOCTYPES = {
	"User", "Has Role", "Role", "DocType", "DocField", "Custom Field", "Property Setter", "Server Script", "Client Script",
	"System Settings", "Error Log", "Access Log", "Activity Log", "Version", "Session Default Settings", "OAuth Client",
	"OAuth Bearer Token", "Integration Request", "Email Account", "Social Login Key", "LDAP Settings", "Payment Gateway",
	"SaaS Settings", "SaaS Tenant", "SaaS Pool Site", "SaaS Payment Gateway", "SaaS Signup Request", "SaaS Tenant Company",
	"Fatoora Device", "Neotec AI Log", "Webhook", "Scheduled Job Type", "Data Import", "Prepared Report", "File",
	"Communication", "Email Queue", "Deleted Document", "Comment", "User Permission", "Document Share Key",
}
ALL_TOOLS = ("business_snapshot", "list_records", "get_record", "aggregate", "knowledge_search", "explain_zatca", "propose_draft", "open_view")


# ------------------------------------------------------------------ pure helpers (unit-tested)
def is_secret_field(fieldname: str) -> bool:
	f = (fieldname or "").lower()
	return any(h in f for h in SECRET_HINTS)


def clean_filters(filters, allowed: set) -> list:
	"""Accept {"field": value | [op, value]} or [[field, op, value], ...]; drop anything unknown."""
	ops = {"=", "!=", ">", "<", ">=", "<=", "like", "not like", "in", "not in", "between", "is"}
	out = []
	if isinstance(filters, dict):
		items = [[k, *(v if isinstance(v, list) and len(v) == 2 and str(v[0]).lower() in ops else ["=", v])] for k, v in filters.items()]
	elif isinstance(filters, list):
		items = [f[-3:] if isinstance(f, list) and len(f) >= 3 else None for f in filters]
	else:
		items = []
	for it in items:
		if not it:
			continue
		field, op, value = it[0], str(it[1]).lower(), it[2]
		if not FIELD_RE.match(str(field)) or field not in allowed or op not in ops or is_secret_field(field):
			continue
		out.append([field, op, value])
	return out


# ------------------------------------------------------------------ meta helpers
def _check_doctype(doctype: str, ptype="read"):
	if not doctype or doctype in BLOCKED_DOCTYPES or not frappe.db.exists("DocType", doctype):
		raise PermissionError(f"{doctype} is not available to the assistant")
	meta = frappe.get_meta(doctype)
	if meta.istable or meta.issingle:
		raise PermissionError(f"{doctype} is not available to the assistant")
	if not frappe.has_permission(doctype, ptype):
		raise PermissionError(f"You do not have {ptype} access to {doctype}")
	return meta


def _visible_fields(meta) -> list:
	return [df.fieldname for df in meta.fields if df.fieldtype not in HIDDEN_TYPES and not is_secret_field(df.fieldname)
		and df.fieldtype != "Long Text" and not df.hidden]


def _allowed(meta) -> set:
	return set(_visible_fields(meta)) | STANDARD_FIELDS


def _jsonable(v):
	if isinstance(v, (str, int, float, bool)) or v is None:
		return v
	return str(v)


# ------------------------------------------------------------------ tools
def list_records(doctype: str, filters=None, fields=None, order_by: str | None = None, limit: int = 20):
	meta = _check_doctype(doctype)
	allowed = _allowed(meta)
	fields = [f for f in (fields or []) if f in allowed][:12] or ["name"] + [f for f in (meta.title_field, "status", "posting_date", "grand_total", "customer", "supplier") if f and f in allowed][:5]
	ob = None
	if order_by:
		parts = str(order_by).split()
		if parts and parts[0] in allowed:
			ob = f"{parts[0]} {'asc' if len(parts) > 1 and parts[1].lower() == 'asc' else 'desc'}"
	rows = frappe.get_list(doctype, filters=clean_filters(filters, allowed), fields=list(dict.fromkeys(["name", *fields])),
		order_by=ob or "modified desc", limit_page_length=max(1, min(int(limit or 20), MAX_ROWS)))
	return {"doctype": doctype, "count": len(rows), "rows": [{k: _jsonable(v) for k, v in r.items()} for r in rows]}


def get_record(doctype: str, name: str):
	meta = _check_doctype(doctype)
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("read")
	out = {f: _jsonable(doc.get(f)) for f in ["name", *_visible_fields(meta)] if doc.get(f) not in (None, "", 0)}
	for df in meta.get_table_fields():
		if is_secret_field(df.fieldname):
			continue
		cmeta = frappe.get_meta(df.options)
		cf = [f for f in _visible_fields(cmeta)][:10]
		out[df.fieldname] = [{f: _jsonable(r.get(f)) for f in cf if r.get(f) not in (None, "", 0)} for r in (doc.get(df.fieldname) or [])[:25]]
	text = json.dumps(out, ensure_ascii=False, default=str)
	return json.loads(text[:12000]) if len(text) <= 12000 else {"truncated": True, "data": text[:12000]}


def aggregate(doctype: str, metric: str = "count", field: str | None = None, group_by: str | None = None, filters=None):
	"""sum/count/avg/min/max of a numeric field, optionally grouped. Computed in Python from a
	permission-filtered list (works the same on every Frappe version)."""
	meta = _check_doctype(doctype)
	allowed = _allowed(meta)
	metric = (metric or "count").lower()
	if metric not in ("count", "sum", "avg", "min", "max"):
		metric = "count"
	numeric = {df.fieldname for df in meta.fields if df.fieldtype in ("Currency", "Float", "Int", "Percent")}
	if metric != "count" and field not in numeric:
		return {"error": f"Choose a numeric field of {doctype}: {', '.join(sorted(numeric)[:20])}"}
	if group_by and group_by not in allowed:
		group_by = None
	fields = ["name"] + ([field] if field else []) + ([group_by] if group_by else [])
	rows = frappe.get_list(doctype, filters=clean_filters(filters, allowed), fields=fields, limit_page_length=5000)
	groups = {}
	for r in rows:
		key = str(r.get(group_by)) if group_by else "total"
		groups.setdefault(key, []).append(flt(r.get(field)) if field else 1)
	def agg(vals):
		if metric == "count":
			return len(vals)
		if metric == "sum":
			return round(sum(vals), 2)
		if metric == "avg":
			return round(sum(vals) / len(vals), 2) if vals else 0
		return round((min if metric == "min" else max)(vals), 2) if vals else 0
	result = sorted(({"group": k, "value": agg(v)} for k, v in groups.items()), key=lambda x: -x["value"])[:25]
	return {"doctype": doctype, "metric": metric, "field": field, "group_by": group_by, "rows_scanned": len(rows), "result": result,
		"note": "Scanned the first 5000 matching records" if len(rows) >= 5000 else ""}


def _period_range(period: str):
	today = getdate(nowdate())
	p = (period or "this_month").lower()
	if p == "today":
		return today, today
	if p == "yesterday":
		d = add_days(today, -1)
		return d, d
	if p == "last_month":
		start = get_first_day(add_months(today, -1))
		return start, get_last_day(start)
	if p == "this_year":
		return getdate(f"{today.year}-01-01"), today
	if p == "last_7_days":
		return add_days(today, -6), today
	return get_first_day(today), today


def business_snapshot(period: str = "this_month", company: str | None = None):
	start, end = _period_range(period)
	out = {"period": f"{start} to {end}", "currency": "SAR"}
	base = {"docstatus": 1, "posting_date": ["between", [start, end]]}
	if company:
		base["company"] = company

	def total(dt, fieldnames=("grand_total",), extra=None):
		if not frappe.db.exists("DocType", dt) or not frappe.has_permission(dt, "read"):
			return None
		rows = frappe.get_list(dt, filters={**base, **(extra or {})}, fields=["name", *fieldnames], limit_page_length=20000)
		return rows

	si = total("Sales Invoice", ("grand_total", "customer_name", "is_return"))
	if si is not None:
		out["sales_total"] = round(sum(flt(r.grand_total) for r in si), 2)
		out["sales_invoices"] = len([r for r in si if not r.is_return])
		top = {}
		for r in si:
			top[r.customer_name] = top.get(r.customer_name, 0) + flt(r.grand_total)
		out["top_customers"] = [{"customer": k, "total": round(v, 2)} for k, v in sorted(top.items(), key=lambda x: -x[1])[:5]]
	pi = total("Purchase Invoice")
	if pi is not None:
		out["purchases_total"] = round(sum(flt(r.grand_total) for r in pi), 2)
	if frappe.has_permission("Sales Invoice", "read"):
		f = {"docstatus": 1, "outstanding_amount": [">", 0]}
		if company:
			f["company"] = company
		rec = frappe.get_list("Sales Invoice", filters=f, fields=["outstanding_amount", "due_date", "customer_name"], limit_page_length=20000)
		out["receivables_open"] = round(sum(flt(r.outstanding_amount) for r in rec), 2)
		overdue = [r for r in rec if r.due_date and getdate(r.due_date) < getdate(nowdate())]
		out["receivables_overdue"] = round(sum(flt(r.outstanding_amount) for r in overdue), 2)
		out["overdue_invoices"] = len(overdue)
	if frappe.db.exists("DocType", "Fatoora Invoice") and frappe.has_permission("Fatoora Invoice", "read"):
		f = {"status": ["in", ["Pending", "Failed", "Rejected"]]}
		if company:
			f["company"] = company
		out["zatca_needing_attention"] = frappe.db.count("Fatoora Invoice", f) if frappe.has_permission("Fatoora Invoice", "read") else None
	return out


def knowledge_search(query: str, agent: str | None = None):
	words = {w for w in re.findall(r"\w+", (query or "").lower()) if len(w) > 2}
	if not words:
		return {"results": []}
	rows = frappe.get_all("Neotec AI Knowledge", filters={"enabled": 1}, fields=["name", "title", "content", "agent"])
	scored = []
	for r in rows:
		if r.agent and agent and r.agent != agent:
			continue
		text = strip_html(r.content or "")
		body = text.lower()
		score = sum(3 for w in words if w in (r.title or "").lower()) + sum(body.count(w) for w in words)
		if score:
			scored.append((score, r.title, text[:1500]))
	scored.sort(reverse=True)
	return {"results": [{"title": t, "content": c} for _s, t, c in scored[:3]]}


def explain_zatca(invoice: str):
	name = invoice
	if not frappe.db.exists("Fatoora Invoice", invoice):
		name = frappe.db.get_value("Sales Invoice", invoice, "fatoora_invoice") or frappe.db.get_value("POS Invoice", invoice, "fatoora_invoice")
	if not name:
		return {"error": "No ZATCA record found for this invoice"}
	fi = frappe.get_doc("Fatoora Invoice", name)
	fi.check_permission("read")
	resp = {}
	try:
		resp = json.loads(fi.zatca_response or "{}")
	except ValueError:
		pass
	vr = ((resp.get("body") or {}).get("validationResults") or {}) if isinstance(resp, dict) else {}
	return {
		"invoice": fi.reference_name, "status": fi.status, "kind": fi.invoice_kind, "type": fi.invoice_subtype, "attempts": fi.attempts,
		"errors": vr.get("errorMessages") or [], "warnings": vr.get("warningMessages") or [],
		"other": (resp.get("body") or {}).get("error") if isinstance(resp.get("body"), dict) else None,
	}


def propose_draft(doctype: str, values: dict, agent_doc=None):
	allowed_dt = {d.strip() for d in ((agent_doc.draft_doctypes if agent_doc else "") or "").splitlines() if d.strip()}
	if doctype not in allowed_dt:
		return {"error": f"This assistant may not prepare {doctype} records"}
	meta = _check_doctype(doctype, "create")
	values = values if isinstance(values, dict) else {}
	clean = {}
	editable = {df.fieldname: df for df in meta.fields if not df.read_only and not is_secret_field(df.fieldname)}
	for k, v in values.items():
		df = editable.get(k)
		if not df:
			continue
		if df.fieldtype == "Table" and isinstance(v, list):
			cmeta = frappe.get_meta(df.options)
			ced = {c.fieldname for c in cmeta.fields if not c.read_only}
			clean[k] = [{ck: cv for ck, cv in (row or {}).items() if ck in ced} for row in v[:50] if isinstance(row, dict)]
		elif df.fieldtype not in HIDDEN_TYPES:
			clean[k] = v
	pid = frappe.generate_hash(length=12)
	frappe.cache.set_value(f"nsaas_ai_prop:{pid}", {"user": frappe.session.user, "doctype": doctype, "values": clean}, expires_in_sec=1800)
	summary = {k: v for k, v in clean.items() if not isinstance(v, list)}
	lines = next((v for v in clean.values() if isinstance(v, list)), [])
	return {"proposal_id": pid, "doctype": doctype, "summary": summary, "lines": len(lines),
		"note": "Not saved yet. Ask the user to click Create draft to save it."}


def open_view(doctype: str, name: str | None = None):
	_check_doctype(doctype)
	slug = doctype.lower().replace(" ", "-")
	return {"route": f"/app/{slug}/{name}" if name else f"/app/{slug}"}


@frappe.whitelist(methods=["POST"])
def confirm_draft(proposal_id: str):
	prop = frappe.cache.get_value(f"nsaas_ai_prop:{proposal_id}")
	if not prop or prop.get("user") != frappe.session.user:
		frappe.throw(_("This proposal has expired. Ask the assistant again."))
	doc = frappe.get_doc({"doctype": prop["doctype"], **prop["values"]})
	doc.insert()  # normal permissions and validations apply; stays a draft
	frappe.cache.delete_value(f"nsaas_ai_prop:{proposal_id}")
	frappe.get_doc({"doctype": "Neotec AI Log", "user": frappe.session.user, "feature": "draft_created",
		"reference_doctype": doc.doctype, "reference_name": doc.name, "created_docs": f"{doc.doctype} {doc.name}"}).insert(ignore_permissions=True)
	return {"doctype": doc.doctype, "name": doc.name, "route": f"/app/{doc.doctype.lower().replace(' ', '-')}/{doc.name}"}


# ------------------------------------------------------------------ schemas (OpenAI tool format)
def _fn(name, description, props, required=()):
	return {"type": "function", "function": {"name": name, "description": description,
		"parameters": {"type": "object", "properties": props, "required": list(required)}}}


FILTERS = {"type": "object", "description": 'Field filters, e.g. {"status": "Overdue", "posting_date": [">=", "2026-01-01"]}'}
SCHEMAS = {
	"business_snapshot": _fn("business_snapshot", "Sales, purchases, receivables, overdue and ZATCA issues for a period.",
		{"period": {"type": "string", "enum": ["today", "yesterday", "last_7_days", "this_month", "last_month", "this_year"]},
		 "company": {"type": "string"}}),
	"list_records": _fn("list_records", "List records of an ERPNext DocType the user can read (max 50).",
		{"doctype": {"type": "string"}, "filters": FILTERS, "fields": {"type": "array", "items": {"type": "string"}},
		 "order_by": {"type": "string", "description": "field asc|desc"}, "limit": {"type": "integer"}}, ["doctype"]),
	"get_record": _fn("get_record", "Read one record with its lines.", {"doctype": {"type": "string"}, "name": {"type": "string"}}, ["doctype", "name"]),
	"aggregate": _fn("aggregate", "Count or sum/avg/min/max a numeric field, optionally grouped by a field.",
		{"doctype": {"type": "string"}, "metric": {"type": "string", "enum": ["count", "sum", "avg", "min", "max"]}, "field": {"type": "string"},
		 "group_by": {"type": "string"}, "filters": FILTERS}, ["doctype", "metric"]),
	"knowledge_search": _fn("knowledge_search", "Search the company's own policies, price rules and procedures.", {"query": {"type": "string"}}, ["query"]),
	"explain_zatca": _fn("explain_zatca", "Get the ZATCA status, errors and warnings for an invoice.", {"invoice": {"type": "string"}}, ["invoice"]),
	"propose_draft": _fn("propose_draft", "Prepare (not save) a new draft record for the user to confirm. Use real field names; lines go in the child table field e.g. items.",
		{"doctype": {"type": "string"}, "values": {"type": "object"}}, ["doctype", "values"]),
	"open_view": _fn("open_view", "Give the user a link to a list or a record.", {"doctype": {"type": "string"}, "name": {"type": "string"}}, ["doctype"]),
}


def run(name: str, args: dict, agent_doc=None):
	fn = {"business_snapshot": business_snapshot, "list_records": list_records, "get_record": get_record, "aggregate": aggregate,
		"knowledge_search": lambda **a: knowledge_search(agent=agent_doc.name if agent_doc else None, **a),
		"explain_zatca": explain_zatca, "propose_draft": lambda **a: propose_draft(agent_doc=agent_doc, **a), "open_view": open_view}.get(name)
	if not fn:
		return {"error": f"Unknown tool {name}"}
	try:
		return fn(**(args or {}))
	except (PermissionError, frappe.PermissionError) as exc:
		return {"error": str(exc) or "Not permitted"}
	except TypeError as exc:
		return {"error": f"Bad arguments: {exc}"}
	except frappe.DoesNotExistError:
		return {"error": "Record not found"}
	except Exception as exc:
		frappe.log_error(title=f"Neotec AI tool {name} failed")
		return {"error": str(exc)[:300]}
