"""Invoice hashing, XAdES signing and QR embedding (ZATCA Phase 2). Pure Python."""

import base64
import hashlib
from datetime import datetime, timezone

from lxml import etree

from . import qr as qrmod
from .constants import NS
from .crypto import ZatcaCertificate, sign_digest
from .ubl import fmt

# NOTE: whitespace inside these two templates is significant. The signed
# properties hash is computed over SIGNED_PROPS_FOR_HASH and the very same
# indentation must appear inside UBL_EXTENSIONS.
SIGNED_PROPS_FOR_HASH = (
	'<xades:SignedProperties xmlns:xades="http://uri.etsi.org/01903/v1.3.2#" Id="xadesSignedProperties">\n'
	"                                    <xades:SignedSignatureProperties>\n"
	"                                        <xades:SigningTime>{signing_time}</xades:SigningTime>\n"
	"                                        <xades:SigningCertificate>\n"
	"                                            <xades:Cert>\n"
	"                                                <xades:CertDigest>\n"
	'                                                    <ds:DigestMethod xmlns:ds="http://www.w3.org/2000/09/xmldsig#" Algorithm="http://www.w3.org/2001/04/xmlenc#sha256"/>\n'
	'                                                    <ds:DigestValue xmlns:ds="http://www.w3.org/2000/09/xmldsig#">{cert_hash}</ds:DigestValue>\n'
	"                                                </xades:CertDigest>\n"
	"                                                <xades:IssuerSerial>\n"
	'                                                    <ds:X509IssuerName xmlns:ds="http://www.w3.org/2000/09/xmldsig#">{issuer}</ds:X509IssuerName>\n'
	'                                                    <ds:X509SerialNumber xmlns:ds="http://www.w3.org/2000/09/xmldsig#">{serial}</ds:X509SerialNumber>\n'
	"                                                </xades:IssuerSerial>\n"
	"                                            </xades:Cert>\n"
	"                                        </xades:SigningCertificate>\n"
	"                                    </xades:SignedSignatureProperties>\n"
	"                                </xades:SignedProperties>"
)

UBL_EXTENSIONS = """<ext:UBLExtensions>
    <ext:UBLExtension>
        <ext:ExtensionURI>urn:oasis:names:specification:ubl:dsig:enveloped:xades</ext:ExtensionURI>
        <ext:ExtensionContent>
            <sig:UBLDocumentSignatures xmlns:sig="urn:oasis:names:specification:ubl:schema:xsd:CommonSignatureComponents-2" xmlns:sac="urn:oasis:names:specification:ubl:schema:xsd:SignatureAggregateComponents-2" xmlns:sbc="urn:oasis:names:specification:ubl:schema:xsd:SignatureBasicComponents-2">
                <sac:SignatureInformation>
                    <cbc:ID>urn:oasis:names:specification:ubl:signature:1</cbc:ID>
                    <sbc:ReferencedSignatureID>urn:oasis:names:specification:ubl:signature:Invoice</sbc:ReferencedSignatureID>
                    <ds:Signature xmlns:ds="http://www.w3.org/2000/09/xmldsig#" Id="signature">
                        <ds:SignedInfo>
                            <ds:CanonicalizationMethod Algorithm="http://www.w3.org/2006/12/xml-c14n11"/>
                            <ds:SignatureMethod Algorithm="http://www.w3.org/2001/04/xmldsig-more#ecdsa-sha256"/>
                            <ds:Reference Id="invoiceSignedData" URI="">
                                <ds:Transforms>
                                    <ds:Transform Algorithm="http://www.w3.org/TR/1999/REC-xpath-19991116">
                                        <ds:XPath>not(//ancestor-or-self::ext:UBLExtensions)</ds:XPath>
                                    </ds:Transform>
                                    <ds:Transform Algorithm="http://www.w3.org/TR/1999/REC-xpath-19991116">
                                        <ds:XPath>not(//ancestor-or-self::cac:Signature)</ds:XPath>
                                    </ds:Transform>
                                    <ds:Transform Algorithm="http://www.w3.org/TR/1999/REC-xpath-19991116">
                                        <ds:XPath>not(//ancestor-or-self::cac:AdditionalDocumentReference[cbc:ID='QR'])</ds:XPath>
                                    </ds:Transform>
                                    <ds:Transform Algorithm="http://www.w3.org/2006/12/xml-c14n11"/>
                                </ds:Transforms>
                                <ds:DigestMethod Algorithm="http://www.w3.org/2001/04/xmlenc#sha256"/>
                                <ds:DigestValue>{invoice_hash}</ds:DigestValue>
                            </ds:Reference>
                            <ds:Reference Type="http://www.w3.org/2000/09/xmldsig#SignatureProperties" URI="#xadesSignedProperties">
                                <ds:DigestMethod Algorithm="http://www.w3.org/2001/04/xmlenc#sha256"/>
                                <ds:DigestValue>{signed_props_hash}</ds:DigestValue>
                            </ds:Reference>
                        </ds:SignedInfo>
                        <ds:SignatureValue>{signature}</ds:SignatureValue>
                        <ds:KeyInfo>
                            <ds:X509Data>
                                <ds:X509Certificate>{certificate}</ds:X509Certificate>
                            </ds:X509Data>
                        </ds:KeyInfo>
                        <ds:Object>
                            <xades:QualifyingProperties xmlns:xades="http://uri.etsi.org/01903/v1.3.2#" Target="signature">
                                <xades:SignedProperties Id="xadesSignedProperties">
                                    <xades:SignedSignatureProperties>
                                        <xades:SigningTime>{signing_time}</xades:SigningTime>
                                        <xades:SigningCertificate>
                                            <xades:Cert>
                                                <xades:CertDigest>
                                                    <ds:DigestMethod Algorithm="http://www.w3.org/2001/04/xmlenc#sha256"/>
                                                    <ds:DigestValue>{cert_hash}</ds:DigestValue>
                                                </xades:CertDigest>
                                                <xades:IssuerSerial>
                                                    <ds:X509IssuerName>{issuer}</ds:X509IssuerName>
                                                    <ds:X509SerialNumber>{serial}</ds:X509SerialNumber>
                                                </xades:IssuerSerial>
                                            </xades:Cert>
                                        </xades:SigningCertificate>
                                    </xades:SignedSignatureProperties>
                                </xades:SignedProperties>
                            </xades:QualifyingProperties>
                        </ds:Object>
                    </ds:Signature>
                </sac:SignatureInformation>
            </sig:UBLDocumentSignatures>
        </ext:ExtensionContent>
    </ext:UBLExtension>
</ext:UBLExtensions>"""


def invoice_hash(xml: str) -> tuple:
	"""Return (hash_b64, digest_bytes) per ZATCA transforms + C14N."""
	parser = etree.XMLParser(remove_blank_text=False)
	root = etree.fromstring(xml.encode("utf-8"), parser)
	for el in root.xpath("ext:UBLExtensions", namespaces=NS):
		root.remove(el)
	for el in root.xpath("cac:Signature", namespaces=NS):
		root.remove(el)
	for el in root.xpath("cac:AdditionalDocumentReference[cbc:ID='QR']", namespaces=NS):
		root.remove(el)
	canon = etree.tostring(root, method="c14n", exclusive=False, with_comments=False)
	digest = hashlib.sha256(canon).digest()
	return base64.b64encode(digest).decode(), digest


def _hex_b64(text: str) -> str:
	return base64.b64encode(hashlib.sha256(text.encode()).hexdigest().encode()).decode()


def sign(unsigned_xml: str, totals: dict, doc: dict, private_key_pem: str, binary_security_token: str, signing_time: datetime = None) -> dict:
	"""Sign a compact unsigned UBL invoice. Returns dict(xml, invoice_hash, signature, qr)."""
	cert = ZatcaCertificate(binary_security_token)
	hash_b64, digest = invoice_hash(unsigned_xml.replace("__QR__", ""))
	signature = sign_digest(private_key_pem, digest)

	st = (signing_time or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%S")
	params = dict(signing_time=st, cert_hash=cert.cert_hash, issuer=cert.issuer_name, serial=cert.serial_number)
	signed_props_hash = _hex_b64(SIGNED_PROPS_FOR_HASH.format(**params))

	seller = doc["seller"]
	qr_ts = f"{doc['issue_date']}T{doc['issue_time']}"
	qr = qrmod.phase2_qr(
		seller["name"],
		seller["vat"],
		qr_ts,
		fmt(totals["tax_inclusive"]),
		fmt(totals["tax_total"]),
		hash_b64,
		signature,
		cert.public_key_der,
		cert.signature if doc.get("type") == "simplified" else None,
	)

	ext = UBL_EXTENSIONS.format(
		invoice_hash=hash_b64,
		signed_props_hash=signed_props_hash,
		signature=signature,
		certificate=cert.cert_b64,
		**params,
	)
	xml = unsigned_xml.replace("__QR__", qr)
	# insert UBLExtensions as the first child of <Invoice ...>
	start = xml.index("<Invoice ")
	end = xml.index(">", start) + 1
	xml = xml[:end] + ext + xml[end:]

	# sanity: hash of final doc must equal hash of unsigned doc
	check, _ = invoice_hash(xml)
	if check != hash_b64:
		raise ValueError("Invoice hash changed after signing - XML assembly error")
	return {"xml": xml, "invoice_hash": hash_b64, "signature": signature, "qr": qr}
