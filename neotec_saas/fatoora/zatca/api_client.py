"""Thin client for the ZATCA Fatoora gateway APIs. Pure Python (requests)."""

import base64

import requests

from .constants import ENVIRONMENTS


class ZatcaAPIError(Exception):
	def __init__(self, message, status_code=None, payload=None):
		super().__init__(message)
		self.status_code = status_code
		self.payload = payload


class ZatcaClient:
	def __init__(self, environment: str, timeout: int = 60):
		if environment not in ENVIRONMENTS:
			raise ValueError(f"Unknown ZATCA environment {environment}")
		self.base = ENVIRONMENTS[environment]
		self.timeout = timeout

	@staticmethod
	def _headers(extra=None):
		h = {"Accept": "application/json", "Accept-Language": "en", "Accept-Version": "V2", "Content-Type": "application/json"}
		h.update(extra or {})
		return h

	@staticmethod
	def _basic(token: str, secret: str) -> str:
		return "Basic " + base64.b64encode(f"{token}:{secret}".encode()).decode()

	def _post(self, path, body, headers):
		resp = requests.post(self.base + path, json=body, headers=headers, timeout=self.timeout)
		try:
			data = resp.json()
		except ValueError:
			data = {"raw": resp.text}
		return resp.status_code, data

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
		resp = requests.patch(
			self.base + "/production/csids",
			json={"csr": csr_b64},
			headers=self._headers({"Authorization": self._basic(token, secret), "OTP": str(otp)}),
			timeout=self.timeout,
		)
		data = resp.json() if resp.content else {}
		if resp.status_code not in (200, 428) or not data.get("binarySecurityToken"):
			raise ZatcaAPIError(f"CSID renewal failed ({resp.status_code}): {data}", resp.status_code, data)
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
