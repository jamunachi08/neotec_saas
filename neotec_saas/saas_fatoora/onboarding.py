"""One-click ZATCA onboarding: key + CSR -> compliance CSID -> sample checks -> production CSID."""

import base64
import json

import frappe
from frappe import _
from frappe.utils import now_datetime

from .utils import dec, enc
from .zatca import crypto, signer, ubl
from .zatca.api_client import ZatcaClient, interpret
from .zatca.constants import INITIAL_PIH, SANDBOX_OTP
from .zatca.samples import sample_documents
from .mapper import seller_from_device


@frappe.whitelist()
def start(device: str, otp: str | None = None):
	frappe.only_for(("System Manager", "Fatoora Manager"))
	doc = frappe.get_doc("Fatoora Device", device)
	doc.check_permission("write")
	if doc.street in (None, "", "-") or doc.building_no == "0000" or doc.postal_code == "00000" or doc.district in (None, "", "-") or doc.crn == "0000000000":
		frappe.throw(_("Complete the seller's registered address (street, building no, district, postal code) and CR number first - they are sent to ZATCA."))
	if doc.environment == "Sandbox":
		otp = otp or SANDBOX_OTP
	otp = "".join(str(otp or "").split())
	if not (len(otp) == 6 and all(c in "0123456789" for c in otp)):
		frappe.throw(_("Enter the 6-digit OTP from the Fatoora portal (fatoora.zatca.gov.sa > Onboard new solution unit)."))
	doc.db_set({"status": "Not Onboarded", "onboarding_log": ""})
	frappe.enqueue(
		"neotec_saas.saas_fatoora.onboarding.run",
		queue="long",
		timeout=900,
		device=device,
		otp=str(otp).strip(),
		user=frappe.session.user,
		enqueue_after_commit=True,
	)
	return {"queued": True}


class _Log:
	def __init__(self, device, user):
		self.device, self.user, self.lines = device, user, []

	def __call__(self, msg, progress=None):
		line = f"{now_datetime().strftime('%H:%M:%S')}  {msg}"
		self.lines.append(line)
		frappe.db.set_value("Fatoora Device", self.device, "onboarding_log", "\n".join(self.lines), update_modified=False)
		frappe.db.commit()
		frappe.publish_realtime(
			"fatoora_onboarding", {"device": self.device, "message": msg, "progress": progress}, user=self.user
		)


def run(device: str, otp: str, user: str | None = None):
	log = _Log(device, user)
	doc = frappe.get_doc("Fatoora Device", device)
	from .monitor import api_logger

	client = ZatcaClient(doc.environment, logger=api_logger(doc))
	try:
		log(_("Generating private key and CSR"), 5)
		key = crypto.generate_private_key_pem()
		csr = crypto.build_csr(
			key,
			environment=doc.environment,
			common_name=f"{doc.device_name}-{doc.vat_number}"[:64],
			organization=doc.seller_name,
			organization_unit=doc.branch_name or "Main Branch",
			egs_serial=doc.egs_serial,
			vat_number=doc.vat_number,
			invoice_types=doc.invoice_types or "1100",
			location=f"{doc.city} {doc.district}".strip(),
			industry=doc.industry or "Retail",
		)
		doc.db_set({"private_key_enc": enc(key), "csr": csr}, update_modified=False)

		log(_("Requesting compliance CSID with OTP"), 15)
		comp = client.compliance_csid(csr, otp)
		doc.db_set(
			{
				"compliance_token": comp["binarySecurityToken"],
				"compliance_secret_enc": enc(comp["secret"]),
				"compliance_request_id": str(comp.get("requestID")),
				"status": "Compliance CSID Issued",
			},
			update_modified=False,
		)
		token, secret = comp["binarySecurityToken"], comp["secret"]

		docs = sample_documents(seller_from_device(doc), doc.invoice_types or "1100")
		pih = INITIAL_PIH
		for i, d in enumerate(docs, start=1):
			d["icv"], d["pih"] = i, pih
			xml, totals = ubl.build_unsigned(d)
			signed = signer.sign(xml, totals, d, key, token)
			code, data = client.compliance_invoice(
				token, secret, signed["invoice_hash"], d["uuid"], base64.b64encode(signed["xml"].encode()).decode()
			)
			result = interpret(code, data, "compliance")
			label = f"{d['type']} {d['subtype']}"
			if result != "Passed":
				errs = ((data or {}).get("validationResults") or {}).get("errorMessages") or data
				raise Exception(f"Compliance check failed for {label}: {json.dumps(errs, ensure_ascii=False)[:2000]}")
			warns = ((data or {}).get("validationResults") or {}).get("warningMessages") or []
			log(_("Compliance check passed: {0}{1}").format(label, f" ({len(warns)} warnings)" if warns else ""), 20 + i * 10)
			pih = signed["invoice_hash"]
		doc.db_set("status", "Compliance Passed", update_modified=False)

		log(_("Requesting production CSID"), 85)
		prod = client.production_csid(token, secret, doc.compliance_request_id or comp.get("requestID"))
		cert = crypto.ZatcaCertificate(prod["binarySecurityToken"])
		expiry = cert.not_after.replace(tzinfo=None)
		doc.db_set(
			{
				"production_token": prod["binarySecurityToken"],
				"production_secret_enc": enc(prod["secret"]),
				"certificate_expiry": expiry,
				"status": "Active",
				"icv": 0,
				"last_invoice_hash": INITIAL_PIH,
				"onboarded_on": now_datetime(),
			},
			update_modified=False,
		)
		log(_("Done. Device is active - invoices will now be signed and sent to ZATCA."), 100)
	except Exception as exc:
		frappe.db.rollback()
		frappe.db.set_value("Fatoora Device", device, "status", "Failed", update_modified=False)
		log(_("FAILED: {0}").format(str(exc)[:1500]), -1)
		frappe.log_error(title=f"ZATCA onboarding failed for {device}", message=frappe.get_traceback())


def certificate_expiry_alerts():
	"""Daily: warn 30 days before a production certificate or a CR expires."""
	cr_expiry_alerts()
	from .monitor import settings

	soon = frappe.utils.add_days(frappe.utils.nowdate(), int(settings().certificate_alert_days or 30))
	for d in frappe.get_all(
		"Fatoora Device", filters={"status": "Active", "certificate_expiry": ["<", soon]}, fields=["name", "company", "certificate_expiry"]
	):
		recipients = [u.parent for u in frappe.get_all("Has Role", filters={"role": "Fatoora Manager", "parenttype": "User"}, fields=["parent"])]
		if recipients:
			frappe.sendmail(
				recipients=recipients,
				subject=_("ZATCA certificate for {0} expires on {1}").format(d.name, d.certificate_expiry),
				message=_("Re-onboard the device with a new OTP before expiry to keep issuing invoices."),
			)


def cr_expiry_alerts():
	today = frappe.utils.getdate(frappe.utils.nowdate())
	for d in frappe.get_all("Fatoora Device", filters={"cr_expiry": ["is", "set"]}, fields=["name", "company", "cr_expiry"]):
		days = (frappe.utils.getdate(d.cr_expiry) - today).days
		if days not in (30, 14, 7, 1, 0):
			continue
		users = [u.parent for u in frappe.get_all("Has Role", filters={"role": ["in", ["Fatoora Manager", "System Manager"]], "parenttype": "User"}, fields=["parent"]) if u.parent not in ("Administrator", "Guest")]
		if users:
			frappe.sendmail(
				recipients=list(set(users)),
				subject=_("Commercial Registration for {0} expires on {1}").format(d.company, d.cr_expiry),
				message=_("Renew the CR and update it on the ZATCA device {0} so invoices keep the right seller ID.").format(d.name),
			)


# ------------------------------------------------------------------ production CSID renewal
@frappe.whitelist()
def start_renewal(device: str, otp: str):
	"""Renew an active device's production certificate with an OTP from the Fatoora portal
	(Renew existing solution unit). The invoice counter and hash chain continue unchanged."""
	frappe.only_for(("System Manager", "Fatoora Manager"))
	doc = frappe.get_doc("Fatoora Device", device)
	doc.check_permission("write")
	if doc.status != "Active" or not doc.production_token:
		frappe.throw(_("Only an active device can renew its certificate. Use 'Connect to ZATCA' instead."))
	if doc.environment == "Sandbox":
		otp = otp or SANDBOX_OTP
	otp = "".join(str(otp or "").split())
	if not (len(otp) == 6 and all(c in "0123456789" for c in otp)):
		frappe.throw(_("Enter the 6-digit OTP from the Fatoora portal (Renew existing solution unit)."))
	frappe.enqueue(
		"neotec_saas.saas_fatoora.onboarding.run_renewal", queue="long", timeout=900, device=device,
		otp=str(otp).strip(), user=frappe.session.user, enqueue_after_commit=True,
	)
	return {"queued": True}


def run_renewal(device: str, otp: str, user: str | None = None):
	log = _Log(device, user)
	doc = frappe.get_doc("Fatoora Device", device)
	from .monitor import api_logger

	client = ZatcaClient(doc.environment, logger=api_logger(doc))
	try:
		log(_("Renewal: generating a new private key and CSR"), 5)
		key = crypto.generate_private_key_pem()
		csr = crypto.build_csr(
			key, environment=doc.environment, common_name=f"{doc.device_name}-{doc.vat_number}"[:64], organization=doc.seller_name,
			organization_unit=doc.branch_name or "Main Branch", egs_serial=doc.egs_serial, vat_number=doc.vat_number,
			invoice_types=doc.invoice_types or "1100", location=f"{doc.city} {doc.district}".strip(), industry=doc.industry or "Retail",
		)
		log(_("Requesting the renewed certificate with the OTP"), 20)
		data = client.renew_production_csid(doc.production_token, dec(doc.production_secret_enc), csr, otp)
		if (data.get("dispositionMessage") or "").upper() == "NOT_COMPLIANT":
			log(_("ZATCA asks for compliance checks again; running them now"), 35)
			token, secret = data["binarySecurityToken"], data["secret"]
			docs = sample_documents(seller_from_device(doc), doc.invoice_types or "1100")
			pih = INITIAL_PIH
			for i, d in enumerate(docs, start=1):
				d["icv"], d["pih"] = i, pih
				xml, totals = ubl.build_unsigned(d)
				signed = signer.sign(xml, totals, d, key, token)
				code, resp = client.compliance_invoice(token, secret, signed["invoice_hash"], d["uuid"], base64.b64encode(signed["xml"].encode()).decode())
				if interpret(code, resp, "compliance") != "Passed":
					raise Exception(f"Compliance check failed for {d['type']} {d['subtype']}: {json.dumps(resp, ensure_ascii=False)[:1500]}")
				pih = signed["invoice_hash"]
				log(_("Compliance check passed: {0}").format(f"{d['type']} {d['subtype']}"), 35 + i * 8)
			data = client.production_csid(token, secret, data.get("requestID"))
		cert = crypto.ZatcaCertificate(data["binarySecurityToken"])
		doc.db_set(
			{
				"private_key_enc": enc(key), "csr": csr,
				"production_token": data["binarySecurityToken"], "production_secret_enc": enc(data["secret"]),
				"certificate_expiry": cert.not_after.replace(tzinfo=None),
			},
			update_modified=False,
		)
		doc.add_comment("Info", _("Production certificate renewed; valid until {0}").format(cert.not_after.date()))
		log(_("Done. Certificate renewed until {0}. The invoice counter and chain continue.").format(cert.not_after.date()), 100)
	except Exception as exc:
		frappe.db.rollback()
		log(_("RENEWAL FAILED (the current certificate stays in use): {0}").format(str(exc)[:1500]), -1)
		frappe.log_error(title=f"ZATCA certificate renewal failed for {device}", message=frappe.get_traceback())
