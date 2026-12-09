"""HMAC-signed calls between the control plane and tenant / pool sites, plus SSO tokens."""

import base64
import hashlib
import hmac
import json
import time

import frappe
import requests
from frappe import _

WINDOW = 300  # seconds


def _sig(secret: str, ts: str, nonce: str, body: str, path: str = "") -> str:
	"""Signature covers time, nonce, endpoint path and body, so a captured call cannot be
	replayed against a different endpoint."""
	return hmac.new(secret.encode(), f"{ts}.{nonce}.{path}.{body}".encode(), hashlib.sha256).hexdigest()


def signed_call(base_url: str, method: str, secret: str, payload: dict | None = None, timeout: int = 60) -> dict:
	"""POST to <base_url>/api/method/<method> with an HMAC signature. Returns `message`."""
	body = json.dumps(payload or {}, separators=(",", ":"), sort_keys=True, default=str)
	ts, nonce = str(int(time.time())), frappe.generate_hash(length=16)
	path = f"/api/method/{method}"
	resp = requests.post(
		f"{base_url.rstrip('/')}{path}",
		data=body,
		headers={
			"Content-Type": "application/json",
			"Accept": "application/json",
			"X-NSaaS-Timestamp": ts,
			"X-NSaaS-Nonce": nonce,
			"X-NSaaS-Signature": _sig(secret, ts, nonce, body, path),
		},
		timeout=timeout,
	)
	try:
		data = resp.json()
	except ValueError:
		data = {"raw": resp.text[:2000]}
	if resp.status_code != 200:
		msg = data.get("exception") or data.get("_server_messages") or data.get("raw") or data
		raise Exception(f"{method} on {base_url} failed ({resp.status_code}): {str(msg)[:1500]}")
	return data.get("message")


def site_secret() -> str:
	if frappe.conf.get("neotec_saas_secret"):
		return frappe.conf.get("neotec_saas_secret")
	try:
		return frappe.get_single("SaaS Settings").get_password("tenant_secret", raise_exception=False) or ""
	except Exception:
		return ""


def verify_signed_request(secret: str | None = None) -> dict:
	"""Validate an incoming signed request; returns the JSON payload. Tenant/pool sites use their
	own secret; the control plane passes the calling tenant's secret explicitly."""
	secret = secret or site_secret()
	if not secret:
		frappe.throw(_("This site is not linked to a control plane"), frappe.AuthenticationError)
	req = frappe.request
	ts = req.headers.get("X-NSaaS-Timestamp") or ""
	nonce = req.headers.get("X-NSaaS-Nonce") or ""
	sig = req.headers.get("X-NSaaS-Signature") or ""
	body = req.get_data(as_text=True) or ""
	if not ts.isdigit() or abs(time.time() - int(ts)) > WINDOW:
		frappe.throw(_("Request expired"), frappe.AuthenticationError)
	path = (req.path or "").rstrip("/")
	if not hmac.compare_digest(_sig(secret, ts, nonce, body, path), sig):
		frappe.throw(_("Invalid signature"), frappe.AuthenticationError)
	key = f"nsaas_nonce:{nonce}"
	if frappe.cache.get_value(key):
		frappe.throw(_("Replay detected"), frappe.AuthenticationError)
	frappe.cache.set_value(key, 1, expires_in_sec=WINDOW * 2)
	return json.loads(body or "{}")


# ------------------------------------------------------------------ SSO
def make_sso_token(secret: str, email: str, ttl: int = 90) -> str:
	exp = str(int(time.time()) + ttl)
	nonce = frappe.generate_hash(length=12)
	raw = f"{email}|{exp}|{nonce}"
	sig = hmac.new(secret.encode(), raw.encode(), hashlib.sha256).hexdigest()
	return base64.urlsafe_b64encode(f"{raw}|{sig}".encode()).decode()


def read_sso_token(secret: str, token: str) -> str:
	try:
		email, exp, nonce, sig = base64.urlsafe_b64decode(token.encode()).decode().split("|")
	except Exception:
		frappe.throw(_("Invalid login link"), frappe.AuthenticationError)
	good = hmac.new(secret.encode(), f"{email}|{exp}|{nonce}".encode(), hashlib.sha256).hexdigest()
	if not hmac.compare_digest(good, sig) or int(exp) < time.time():
		frappe.throw(_("Login link expired. Open your ERP again from your account page."), frappe.AuthenticationError)
	key = f"nsaas_sso:{nonce}"
	if frappe.cache.get_value(key):
		frappe.throw(_("Login link already used"), frappe.AuthenticationError)
	frappe.cache.set_value(key, 1, expires_in_sec=600)
	return email
