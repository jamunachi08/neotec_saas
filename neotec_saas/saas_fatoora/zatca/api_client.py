"""Thin client for the ZATCA Fatoora gateway APIs. Pure Python (requests)."""

import base64
import time

import requests

from .constants import ENVIRONMENTS


class ZatcaAPIError(Exception):
	def __init__(self, message, status_code=None, payload=None):
		super().__init__(message)
		self.status_code = status_code
		self.payload = payload


OPERATIONS = {
	"/compliance": "Compliance CSID",
	"/compliance/invoices": "Compliance Check",
	"/production/csids": "Production CSID",
	"/invoices/reporting/single": "Reporting",
	"/invoices/clearance/single": "Clearance",
}


class ZatcaClient:
	"""`logger(operation, http_status, data, duration_ms, error)` is called after every request
	(also on network errors) so the app can keep an API log; it must never raise."""

	def __init__(self, environment: str, timeout: int = 60, logger=None):
		if environment not in ENVIRONMENTS:
			raise ValueError(f"Unknown ZATCA environment {environment}")
		self.base = ENVIRONMENTS[environment]
		self.timeout = timeout
		self.logger = logger
		self.last_ms = None
		self.last_status = None

	def _log(self, operation, code, data, ms, error=None):
		self.last_ms, self.last_status = ms, code
		if self.logger:
			try:
				self.logger(operation, code, data, ms, error)
			except Exception:
				pass

	@staticmethod
	def _headers(extra=None):
		h = {"Accept": "application/json", "Accept-Language": "en", "Accept-Version": "V2", "Content-Type": "application/json"}
		h.update(extra or {})
		return h

	@staticmethod
	def _basic(token: str, secret: str) -> str:
		return "Basic " + base64.b64encode(f"{token}:{secret}".encode()).decode()

	def _request(self, method, path, body, headers, operation=None):
		operation = operation or OPERATIONS.get(path, "Other")
		t0 = time.monotonic()
		try:
			resp = requests.request(method, self.base + path, json=body, headers=headers, timeout=self.timeout)
		except requests.RequestException as exc:
			self._log(operation, 0, None, int((time.monotonic() - t0) * 1000), f"{type(exc).__name__}: {exc}")
			raise
		ms = int((time.monotonic() - t0) * 1000)
		try:
			data = resp.json() if resp.content else {}
		except ValueError:
			data = {"raw": resp.text[:2000]}
		self._log(operation, resp.status_code, data, ms)
		return resp.status_code, data

	def _post(self, path, body, headers):
		return self._request("POST", path, body, headers)

	# ------------------------------------------------------------------ onboarding
	def compliance_csid(self, csr_b64: str, otp: str) -> dict:
		code, data = self._post("/compliance", {"csr": csr_b64}, self._headers({"OTP": str(otp)}))
		if code != 200 or not data.get("binarySecurityToken"):
			raise ZatcaAPIError(f"Compliance CSID failed ({code}): {data}", code, data)
		return data

	def compliance_invoice(self, token, secret, invoice_hash, uuid, xml_b64) -> tuple:
		return self._post(
			"/compliance/invoices",
			{"invoiceHash": invoice_hash, "uuid": uuid, "invoice": xml_b64},
			self._headers({"Authorization": self._basic(token, secret)}),
		)

	def production_csid(self, token, secret, compliance_request_id) -> dict:
		code, data = self._post(
			"/production/csids",
			{"compliance_request_id": str(compliance_request_id)},
			self._headers({"Authorization": self._basic(token, secret)}),
		)
		if code != 200 or not data.get("binarySecurityToken"):
			raise ZatcaAPIError(f"Production CSID failed ({code}): {data}", code, data)
		return data

	def renew_production_csid(self, token, secret, csr_b64, otp) -> dict:
		code, data = self._request(
			"PATCH", "/production/csids", {"csr": csr_b64},
			self._headers({"Authorization": self._basic(token, secret), "OTP": str(otp)}), operation="CSID Renewal",
		)
		if code not in (200, 428) or not data.get("binarySecurityToken"):
			raise ZatcaAPIError(f"CSID renewal failed ({code}): {data}", code, data)
		return data

	# ------------------------------------------------------------------ invoices
	def report(self, token, secret, invoice_hash, uuid, xml_b64) -> tuple:
		return self._post(
			"/invoices/reporting/single",
			{"invoiceHash": invoice_hash, "uuid": uuid, "invoice": xml_b64},
			self._headers({"Authorization": self._basic(token, secret), "Clearance-Status": "0"}),
		)

	def clear(self, token, secret, invoice_hash, uuid, xml_b64) -> tuple:
		return self._post(
			"/invoices/clearance/single",
			{"invoiceHash": invoice_hash, "uuid": uuid, "invoice": xml_b64},
			self._headers({"Authorization": self._basic(token, secret), "Clearance-Status": "1"}),
		)


def interpret(status_code: int, data: dict, mode: str) -> str:
	"""Map a ZATCA response to our status. mode = 'clearance'|'reporting'|'compliance'."""
	vr = (data or {}).get("validationResults") or {}
	vstatus = (vr.get("status") or "").upper()
	if status_code in (200, 202):
		if mode == "clearance":
			ok = (data.get("clearanceStatus") or "").upper() == "CLEARED"
			if not ok:
				return "Rejected"
			return "Cleared with Warnings" if vstatus == "WARNING" or status_code == 202 else "Cleared"
		if mode == "reporting":
			ok = (data.get("reportingStatus") or "").upper() == "REPORTED"
			if not ok:
				return "Rejected"
			return "Reported with Warnings" if vstatus == "WARNING" or status_code == 202 else "Reported"
		return "Passed" if vstatus in ("PASS", "WARNING", "") else "Rejected"
	if status_code == 303:
		return "Clearance Switched Off"
	if status_code == 400:
		return "Rejected"
	if status_code == 409:
		return "Duplicate"
	if status_code in (401, 403):
		return "Auth Error"
	return "Failed"


def messages(data: dict) -> dict:
	"""Errors and warnings from a ZATCA response: {errors: [(code, message)], warnings: [...]}."""
	vr = (data or {}).get("validationResults") or {}
	def pick(key):
		out = []
		for m in vr.get(key) or []:
			if isinstance(m, dict):
				out.append(((m.get("code") or m.get("category") or "").strip(), (m.get("message") or "").strip()))
		return out
	errs = pick("errorMessages")
	if not errs and isinstance(data, dict) and data.get("errors"):  # auth / schema errors outside validationResults
		raw = data["errors"]
		errs = [(str(e.get("code", "")), str(e.get("message", e))) if isinstance(e, dict) else ("", str(e)) for e in (raw if isinstance(raw, list) else [raw])]
	return {"errors": errs, "warnings": pick("warningMessages")}
