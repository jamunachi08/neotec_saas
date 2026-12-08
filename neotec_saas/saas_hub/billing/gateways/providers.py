"""KSA payment gateway adapters: Moyasar, Tap, PayTabs, HyperPay (COPYandPAY), Bank Transfer.

All adapters verify payments server-side by querying the provider with the secret
key; webhook/redirect bodies are never trusted on their own.
"""

import re

import requests
from frappe.utils import flt

from .base import Gateway

TIMEOUT = 45


def _minor(amount, currency="SAR") -> int:
	return int(round(flt(amount) * (1000 if currency in ("KWD", "BHD", "OMR") else 100)))


class Moyasar(Gateway):
	API = "https://api.moyasar.com/v1"

	def create_checkout(self, payment, customer):
		r = requests.post(
			f"{self.API}/invoices",
			auth=(self.secret, ""),
			json={
				"amount": _minor(payment.amount, payment.currency),
				"currency": payment.currency,
				"description": f"{payment.name} - {customer.company_name or customer.full_name}"[:250],
				"callback_url": self.webhook_url(payment),
				"success_url": self.return_url(payment),
				"back_url": self.return_url(payment),
				"metadata": {"payment": payment.name, "customer": customer.name},
			},
			timeout=TIMEOUT,
		)
		data = r.json()
		if r.status_code not in (200, 201) or not data.get("url"):
			raise Exception(f"Moyasar error: {data}")
		payment.gateway_reference = data["id"]
		return data["url"]

	def fetch_status(self, payment):
		r = requests.get(f"{self.API}/invoices/{payment.gateway_reference}", auth=(self.secret, ""), timeout=TIMEOUT)
		data = r.json()
		st = (data.get("status") or "").lower()
		status = "Paid" if st == "paid" else "Pending" if st in ("initiated", "on_hold") else "Failed"
		return status, flt(data.get("amount", 0)) / 100, data


class Tap(Gateway):
	API = "https://api.tap.company/v2"

	def create_checkout(self, payment, customer):
		phone = (customer.mobile or "").replace("+966", "").lstrip("0")
		r = requests.post(
			f"{self.API}/charges/",
			headers={"Authorization": f"Bearer {self.secret}"},
			json={
				"amount": flt(payment.amount, 2),
				"currency": payment.currency,
				"threeDSecure": True,
				"save_card": False,
				"description": payment.name,
				"reference": {"transaction": payment.name, "order": payment.invoice or payment.name},
				"customer": {
					"first_name": customer.full_name,
					"email": customer.email,
					**({"phone": {"country_code": "966", "number": phone}} if phone else {}),
				},
				"source": {"id": "src_all"},
				"post": {"url": self.webhook_url(payment)},
				"redirect": {"url": self.return_url(payment)},
			},
			timeout=TIMEOUT,
		)
		data = r.json()
		url = (data.get("transaction") or {}).get("url")
		if r.status_code not in (200, 201) or not url:
			raise Exception(f"Tap error: {data}")
		payment.gateway_reference = data["id"]
		return url

	def fetch_status(self, payment):
		r = requests.get(
			f"{self.API}/charges/{payment.gateway_reference}", headers={"Authorization": f"Bearer {self.secret}"}, timeout=TIMEOUT
		)
		data = r.json()
		st = (data.get("status") or "").upper()
		status = "Paid" if st == "CAPTURED" else "Pending" if st in ("INITIATED", "IN_PROGRESS") else "Failed"
		return status, flt(data.get("amount")), data


class PayTabs(Gateway):
	def _base(self):
		return (self.doc.region_url or "https://secure.paytabs.sa").rstrip("/")

	def create_checkout(self, payment, customer):
		r = requests.post(
			f"{self._base()}/payment/request",
			headers={"authorization": self.secret, "content-type": "application/json"},
			json={
				"profile_id": int(self.doc.profile_id),
				"tran_type": "sale",
				"tran_class": "ecom",
				"cart_id": payment.name,
				"cart_currency": payment.currency,
				"cart_amount": flt(payment.amount, 2),
				"cart_description": payment.name,
				"callback": self.webhook_url(payment),
				"return": self.return_url(payment),
				"hide_shipping": True,
				"customer_details": {
					"name": customer.full_name,
					"email": customer.email,
					"phone": customer.mobile or "",
					"street1": customer.billing_address or "NA",
					"city": customer.city or "Riyadh",
					"state": "01",
					"country": "SA",
					"zip": "00000",
				},
			},
			timeout=TIMEOUT,
		)
		data = r.json()
		if not data.get("redirect_url"):
			raise Exception(f"PayTabs error: {data}")
		payment.gateway_reference = data["tran_ref"]
		return data["redirect_url"]

	def fetch_status(self, payment):
		r = requests.post(
			f"{self._base()}/payment/query",
			headers={"authorization": self.secret, "content-type": "application/json"},
			json={"profile_id": int(self.doc.profile_id), "tran_ref": payment.gateway_reference},
			timeout=TIMEOUT,
		)
		data = r.json()
		code = ((data.get("payment_result") or {}).get("response_status") or "").upper()
		status = "Paid" if code == "A" else "Pending" if code in ("P", "H") else "Failed"
		return status, flt(data.get("cart_amount")), data


class HyperPay(Gateway):
	SUCCESS = re.compile(r"^(000\.000\.|000\.100\.1|000\.[36])")
	PENDING = re.compile(r"^(000\.200)")

	def _base(self):
		return "https://eu-test.oppwa.com" if self.doc.sandbox else "https://eu-prod.oppwa.com"

	def create_checkout(self, payment, customer):
		data = {
			"entityId": self.doc.entity_id,
			"amount": f"{flt(payment.amount):.2f}",
			"currency": payment.currency,
			"paymentType": "DB",
			"merchantTransactionId": payment.name,
			"customer.email": customer.email,
			"customer.givenName": customer.full_name,
			"customer.surname": customer.full_name,
			"billing.street1": customer.billing_address or "NA",
			"billing.city": customer.city or "Riyadh",
			"billing.state": "Riyadh",
			"billing.country": "SA",
			"billing.postcode": "00000",
		}
		r = requests.post(
			f"{self._base()}/v1/checkouts", data=data, headers={"Authorization": f"Bearer {self.secret}"}, timeout=TIMEOUT
		)
		res = r.json()
		if not res.get("id"):
			raise Exception(f"HyperPay error: {res}")
		payment.gateway_reference = res["id"]
		brands = (self.doc.brands or "VISA MASTER").strip()
		return (
			f"{self.base_url()}/cloudpay?payment={payment.name}&checkout={res['id']}"
			f"&brands={brands.replace(' ', '+')}&test={1 if self.doc.sandbox else 0}"
		)

	def fetch_status(self, payment):
		r = requests.get(
			f"{self._base()}/v1/checkouts/{payment.gateway_reference}/payment",
			params={"entityId": self.doc.entity_id},
			headers={"Authorization": f"Bearer {self.secret}"},
			timeout=TIMEOUT,
		)
		data = r.json()
		code = (data.get("result") or {}).get("code") or ""
		status = "Paid" if self.SUCCESS.match(code) else "Pending" if self.PENDING.match(code) else "Failed"
		return status, flt(data.get("amount")), data


class BankTransfer(Gateway):
	def create_checkout(self, payment, customer):
		payment.gateway_reference = payment.name
		payment.method = "Bank Transfer"
		payment.status = "Pending"
		return f"{self.base_url()}/cloud?bank={payment.name}"

	def fetch_status(self, payment):
		return ("Paid" if payment.status == "Paid" else "Pending"), flt(payment.amount), {}


PROVIDERS = {"Moyasar": Moyasar, "Tap": Tap, "PayTabs": PayTabs, "HyperPay": HyperPay, "Bank Transfer": BankTransfer}


def get_adapter(gateway_name: str) -> Gateway:
	import frappe

	doc = frappe.get_doc("SaaS Payment Gateway", gateway_name)
	if not doc.enabled:
		frappe.throw(frappe._("Payment method {0} is disabled").format(gateway_name))
	return PROVIDERS[doc.provider](doc)
