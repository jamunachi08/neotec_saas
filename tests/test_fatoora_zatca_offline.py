import sys, base64, datetime
import os; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "neotec_saas", "saas_fatoora"))
from zatca import crypto, ubl, signer, qr, samples
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from lxml import etree

key_pem = crypto.generate_private_key_pem()
csr_b64 = crypto.build_csr(key_pem, environment="Sandbox", common_name="EGS1-886431145", organization="Neotec Test", organization_unit="Riyadh Branch", egs_serial="1-Neotec|2-SaaS|3-abc123", vat_number="399999999900003", location="Riyadh", industry="Retail")
csr = x509.load_pem_x509_csr(base64.b64decode(csr_b64))
assert csr.is_signature_valid
print("CSR ok:", csr.subject.rfc4514_string())

# fake CA issues cert (simulates ZATCA)
ca_key = ec.generate_private_key(ec.SECP256K1())
ca_name = x509.Name([x509.NameAttribute(NameOID.DOMAIN_COMPONENT,"local"),x509.NameAttribute(NameOID.DOMAIN_COMPONENT,"gov"),x509.NameAttribute(NameOID.DOMAIN_COMPONENT,"extgazt"),x509.NameAttribute(NameOID.COMMON_NAME,"TSZEINVOICE-SubCA-1")])
now = datetime.datetime.now(datetime.timezone.utc)
cert = x509.CertificateBuilder().subject_name(csr.subject).issuer_name(ca_name).public_key(csr.public_key()).serial_number(x509.random_serial_number()).not_valid_before(now).not_valid_after(now+datetime.timedelta(days=365)).sign(ca_key, hashes.SHA256())
bst = base64.b64encode(base64.b64encode(cert.public_bytes(serialization.Encoding.DER))).decode()
zc = crypto.ZatcaCertificate(bst)
print("issuer:", zc.issuer_name)

seller = {"name":"Neotec Test","vat":"399999999900003","crn":"1010010000","street":"King Fahd","building_no":"1234","additional_no":"6829","district":"Olaya","city":"Riyadh","postal_code":"12211","country":"SA"}
pih = "NWZlY2ViNjZmZmM4NmYzOGQ5NTI3ODZjNmQ2OTZjNzljMmRiYzIzOWRkNGU5MWI0NjcyOWQ3M2EyN2ZiNTdlOQ=="
for i, d in enumerate(samples.sample_documents(seller), start=1):
    d["icv"], d["pih"] = i, pih
    xml, t = ubl.build_unsigned(d)
    res = signer.sign(xml, t, d, key_pem, bst)
    root = etree.fromstring(res["xml"].encode())
    # verify signature against cert pubkey
    sigv = root.xpath("//ds:SignatureValue/text()", namespaces={"ds":"http://www.w3.org/2000/09/xmldsig#"})[0]
    zc.cert.public_key().verify(base64.b64decode(sigv), base64.b64decode(res["invoice_hash"]), ec.ECDSA(hashes.SHA256()))
    tags = qr.decode(res["qr"])
    assert tags[6].decode() == res["invoice_hash"] and tags[7].decode() == res["signature"]
    assert (9 in tags) == (d["type"]=="simplified")
    has_qr = "<cbc:ID>QR</cbc:ID>" in res["xml"]
    assert has_qr == (d["type"]=="simplified")
    print(d["type"], d["subtype"], t["tax_exclusive"], t["tax_total"], t["tax_inclusive"], "hash", res["invoice_hash"][:16], "QR tags", sorted(tags))
    pih = res["invoice_hash"]

print("ALL OK")
