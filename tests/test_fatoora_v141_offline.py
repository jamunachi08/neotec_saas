"""Offline checks for v1.4.1: damaged XML restored exactly, mandatory note reasons, national address."""
import base64, datetime, os, sys, types

fr = types.ModuleType("frappe")
fr._ = lambda s, *a, **k: s
fr.whitelist = lambda *a, **k: (lambda f: f)
u = types.ModuleType("frappe.utils")
u.cint = lambda x: int(float(x or 0))
u.flt = lambda x, p=None: round(float(x or 0), p) if p is not None else float(x or 0)
fr.utils = u
sys.modules.update({"frappe": fr, "frappe.utils": u})
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from neotec_saas.saas_fatoora.ksa_data import address_errors, is_saudi, reason_error
from neotec_saas.saas_fatoora.xml_store import is_damaged, restore, verified
from neotec_saas.saas_fatoora.zatca import crypto, rules, samples, signer, ubl

# ---- a signed credit note, then damaged the way Frappe's HTML clean-up damages it
key = crypto.generate_private_key_pem()
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
csr = x509.load_pem_x509_csr(base64.b64decode(crypto.build_csr(key, environment="Sandbox", common_name="EGS1", organization="Neotec",
    organization_unit="Riyadh", egs_serial="1-a|2-b|3-c", vat_number="399999999900003", location="Riyadh", industry="Retail")))
ca = ec.generate_private_key(ec.SECP256K1()); now = datetime.datetime.now(datetime.timezone.utc)
cert = (x509.CertificateBuilder().subject_name(csr.subject).issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "CA")]))
        .public_key(csr.public_key()).serial_number(1).not_valid_before(now).not_valid_after(now + datetime.timedelta(days=30)).sign(ca, hashes.SHA256()))
bst = base64.b64encode(base64.b64encode(cert.public_bytes(serialization.Encoding.DER))).decode()
seller = {"name": "شركة اختبار & شركاه", "vat": "399999999900003", "crn": "1010010000", "street": "King Fahd", "building_no": "1234", "additional_no": "6829",
          "district": "Olaya", "city": "Riyadh", "postal_code": "12345", "country": "SA"}
d = [x for x in samples.sample_documents(seller, "1100") if x["subtype"] == "credit"][0]
d.update(icv=2, pih="NWZlY2ViNjZmZmM4NmYzOGQ5NTI3ODZjNmQ2OTZjNzljMmRiYzIzOWRkNGU5MWI0NjcyOWQ3M2EyN2ZiNTdlOQ==")
x, t = ubl.build_unsigned(d)
s = signer.sign(x, t, d, key, bst)
good = '<?xml version="1.0" encoding="UTF-8"?>\n' + s["xml"].split("?>", 1)[1] if s["xml"].startswith("<?xml") else s["xml"]
damaged = good.replace('<?xml version="1.0" encoding="UTF-8"?>', '<!--?xml version=&quot;1.0&quot; encoding=&quot;UTF-8&quot;?-->')
body = damaged.split("-->", 1)
damaged = body[0] + "-->" + body[1].replace("<", "&lt;").replace(">", "&gt;") if len(body) == 2 else damaged.replace("<", "&lt;").replace(">", "&gt;")
assert is_damaged(damaged) and not is_damaged(good)
fixed = restore(damaged)
assert verified(fixed, s["invoice_hash"]), "restored XML must hash to the signed hash"
assert "&amp;" in fixed, "escaped ampersands in names must survive"
assert restore(good) == good
assert not verified(fixed.replace("King Fahd", "King Khalid"), s["invoice_hash"]), "a changed invoice must not pass"
assert not verified("&lt;Invoice", None)
print("XML RESTORE OK")

# ---- credit / debit note reason
for bad in ("", "No Remarks", "no remarks.", "-", "N/A", "Return", "Credit Note", "abc"):
    assert reason_error(bad), bad
for ok in ("Goods returned damaged", "Price corrected after agreement", "إرجاع بضاعة تالفة"):
    assert reason_error(ok) is None, ok
# the XML builder no longer invents a reason, and the validator catches a missing one
d2 = dict(d, instruction_note=None)
x2, t2 = ubl.build_unsigned(d2)
assert "InstructionNote" not in x2
s2 = signer.sign(x2, t2, d2, key, bst)
assert any(i["level"] == "error" for i in rules.validate(s2["xml"], today=datetime.date(2030, 1, 1))), "missing reason must be an error"
print("REASON OK")

# ---- national address
full = {"street": "Al Jamiah St", "building_no": "9553", "additional_no": "2468", "district": "Al Jamiah", "city": "Riyadh", "postal_code": "12642"}
assert address_errors(full) == []
assert address_errors(dict(full, additional_no="")) == ["additional number (4 digits)"]
assert len(address_errors({"street": "", "building_no": "12", "additional_no": "x", "district": "", "city": "", "postal_code": "1234"})) == 6
assert is_saudi("Saudi Arabia") and is_saudi("SA") and not is_saudi("Germany")
# the buyer's additional number reaches the XML
d3 = [x for x in samples.sample_documents(seller, "1100") if x["type"] == "standard" and x["subtype"] == "invoice"][0]
d3 = dict(d3, icv=3, pih=d["pih"], buyer=dict(d3["buyer"], additional_no="2468"))
x3, _t3 = ubl.build_unsigned(d3)
cust = x3.split("<cac:AccountingCustomerParty>")[1]
assert "<cbc:PlotIdentification>2468</cbc:PlotIdentification>" in cust
print("ADDRESS OK")
print("ALL OK")
