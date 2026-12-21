"""Key, CSR and certificate helpers for ZATCA. Pure Python (cryptography)."""

import base64
import hashlib

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID, ObjectIdentifier

from .constants import CERT_TEMPLATE

OID_CERT_TEMPLATE = ObjectIdentifier("1.3.6.1.4.1.311.20.2")
OID_SN = ObjectIdentifier("2.5.4.4")  # surname -> EGS serial "1-x|2-y|3-z"
OID_UID = ObjectIdentifier("0.9.2342.19200300.100.1.1")  # VAT number
OID_TITLE = ObjectIdentifier("2.5.4.12")  # invoice types e.g. 1100
OID_REGISTERED_ADDRESS = ObjectIdentifier("2.5.4.26")
OID_BUSINESS_CATEGORY = ObjectIdentifier("2.5.4.15")


def generate_private_key_pem() -> str:
	key = ec.generate_private_key(ec.SECP256K1())
	return key.private_bytes(
		serialization.Encoding.PEM,
		serialization.PrivateFormat.TraditionalOpenSSL,
		serialization.NoEncryption(),
	).decode()


def load_private_key(pem: str):
	return serialization.load_pem_private_key(pem.encode(), password=None)


def _printable_string_der(value: str) -> bytes:
	raw = value.encode("ascii")
	if len(raw) > 127:
		raise ValueError("Template name too long")
	return b"\x13" + bytes([len(raw)]) + raw


def build_csr(
	private_key_pem: str,
	*,
	environment: str,
	common_name: str,
	organization: str,
	organization_unit: str,
	egs_serial: str,
	vat_number: str,
	invoice_types: str = "1100",
	location: str = "Riyadh",
	industry: str = "Retail",
	country: str = "SA",
) -> str:
	"""Return the CSR as base64(PEM) - the exact format the /compliance API expects."""
	key = load_private_key(private_key_pem)
	subject = x509.Name(
		[
			x509.NameAttribute(NameOID.COUNTRY_NAME, country),
			x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, organization_unit[:64]),
			x509.NameAttribute(NameOID.ORGANIZATION_NAME, organization[:64]),
			x509.NameAttribute(NameOID.COMMON_NAME, common_name[:64]),
		]
	)
	alt = x509.Name(
		[
			x509.NameAttribute(OID_SN, egs_serial),
			x509.NameAttribute(OID_UID, vat_number),
			x509.NameAttribute(OID_TITLE, invoice_types),
			x509.NameAttribute(OID_REGISTERED_ADDRESS, location[:64]),
			x509.NameAttribute(OID_BUSINESS_CATEGORY, industry[:64]),
		]
	)
	template = CERT_TEMPLATE.get(environment, CERT_TEMPLATE["Production"])
	builder = (
		x509.CertificateSigningRequestBuilder()
		.subject_name(subject)
		.add_extension(
			x509.UnrecognizedExtension(OID_CERT_TEMPLATE, _printable_string_der(template)),
			critical=False,
		)
		.add_extension(x509.SubjectAlternativeName([x509.DirectoryName(alt)]), critical=False)
	)
	csr = builder.sign(key, hashes.SHA256())
	pem = csr.public_bytes(serialization.Encoding.PEM)
	return base64.b64encode(pem).decode()


class ZatcaCertificate:
	"""Wraps the binarySecurityToken returned by ZATCA.

	binarySecurityToken = base64( base64(DER) )  -> cert_b64 = base64(DER) text
	"""

	def __init__(self, binary_security_token: str):
		self.token = binary_security_token.strip()
		self.cert_b64 = base64.b64decode(self.token).decode().strip()
		self.der = base64.b64decode(self.cert_b64)
		self.cert = x509.load_der_x509_certificate(self.der)

	@property
	def cert_hash(self) -> str:
		"""ZATCA quirk: base64( hex( sha256(cert_b64 text) ) )."""
		return base64.b64encode(hashlib.sha256(self.cert_b64.encode()).hexdigest().encode()).decode()

	@property
	def issuer_name(self) -> str:
		return ", ".join(rdn.rfc4514_string() for rdn in reversed(self.cert.issuer.rdns))

	@property
	def serial_number(self) -> str:
		return str(self.cert.serial_number)

	@property
	def public_key_der(self) -> bytes:
		return self.cert.public_key().public_bytes(
			serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
		)

	@property
	def signature(self) -> bytes:
		return self.cert.signature

	@property
	def not_after(self):
		try:
			return self.cert.not_valid_after_utc
		except AttributeError:  # cryptography < 42
			return self.cert.not_valid_after


def sign_digest(private_key_pem: str, digest: bytes) -> str:
	"""ECDSA-SHA256 over the invoice hash bytes (same as ZATCA SDK). Returns base64."""
	key = load_private_key(private_key_pem)
	sig = key.sign(digest, ec.ECDSA(hashes.SHA256()))
	return base64.b64encode(sig).decode()


def public_key_der_from_private(private_key_pem: str) -> bytes:
	key = load_private_key(private_key_pem)
	return key.public_key().public_bytes(
		serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
	)
