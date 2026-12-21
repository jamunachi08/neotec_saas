"""Offline checks for the v1.2 invoice scenarios and the local validator (no bench, no ZATCA).

Builds and signs every scenario (plain, export, advance 386, credit with several references,
supply dates and references, allowance + charge, price discount, advance deduction with rounding,
zero-rated deduction), checks each one passes local validation, then breaks invoices on purpose
and checks the validator catches each break. Also covers the pure helpers in scenarios/tax_setup.
"""
import base64, datetime, os, sys, types

# minimal frappe stub so scenarios/tax_setup import without a bench
fr = types.ModuleType("frappe")
fr._ = lambda s, *a, **k: s
fr.whitelist = lambda *a, **k: (lambda f: f)
fr._dict = dict
u = types.ModuleType("frappe.utils")
u.cint = lambda x: int(float(x or 0))
u.flt = lambda x, p=None: round(float(x or 0), p) if p is not None else float(x or 0)
for n in ("add_days", "add_to_date", "getdate", "now_datetime", "nowdate", "get_datetime"):
    setattr(u, n, lambda *a, **k: None)
fr.utils = u
sys.modules.update({"frappe": fr, "frappe.utils": u})
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from neotec_saas.saas_fatoora.zatca import crypto, rules, samples, signer, ubl
from neotec_saas.saas_fatoora.scenarios import flag_errors, prepayment_from_xml
from neotec_saas.saas_fatoora.tax_setup import check_vat_rows

# ---- test certificate from a local test CA (stands in for ZATCA)
key_pem = crypto.generate_private_key_pem()
csr = x509.load_pem_x509_csr(base64.b64decode(crypto.build_csr(
    key_pem, environment="Sandbox", common_name="EGS1-886431145", organization="Neotec Test", organization_unit="Riyadh",
    egs_serial="1-Neotec|2-Fatoora|3-test", vat_number="399999999900003", location="Riyadh", industry="Retail")))
ca_key = ec.generate_private_key(ec.SECP256K1())
now = datetime.datetime.now(datetime.timezone.utc)
cert = (x509.CertificateBuilder().subject_name(csr.subject)
        .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test-SubCA")]))
        .public_key(csr.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now).not_valid_after(now + datetime.timedelta(days=365)).sign(ca_key, hashes.SHA256()))
bst = base64.b64encode(base64.b64encode(cert.public_bytes(serialization.Encoding.DER))).decode()

seller = {"name": "شركة اختبار", "vat": "399999999900003", "crn": "1010010000", "street": "King Fahd", "building_no": "1234", "additional_no": "6829",
          "district": "Olaya", "city": "Riyadh", "postal_code": "12345", "country": "SA"}
PIH = "NWZlY2ViNjZmZmM4NmYzOGQ5NTI3ODZjNmQ2OTZjNzljMmRiYzIzOWRkNGU5MWI0NjcyOWQ3M2EyN2ZiNTdlOQ=="
docs = samples.sample_documents(seller, "1100")
base = dict(docs[0]); base.update(icv=1, pih=PIH)
TODAY = datetime.date(2030, 1, 1)

SCEN = {
    "plain": {},
    "export": {"flags": {"export": 1}, "buyer": {"name": "Acme GmbH", "country": "DE", "street": "Main", "city": "Berlin"}},
    "advance 386": {"subtype": "prepayment"},
    "credit 2 refs": {"subtype": "credit", "billing_references": ["SINV-1", "LEGACY-77"], "instruction_note": "Return"},
    "dates + refs": {"supply_end_date": base["issue_date"], "order_reference": "PO-123", "contract_reference": "CT-9"},
    "allowance+charge": {"allowances": [{"amount": 10, "category": "S", "percent": 15, "reason": "Discount", "reason_code": "95"}],
                         "charges": [{"amount": 20, "category": "S", "percent": 15, "reason": "Freight", "reason_code": "FC"}]},
    "price discount": {"lines": [{"id": 1, "name": "A", "qty": 2, "unit_price": 45, "gross_price": 50, "tax_category": "S", "tax_percent": 15}]},
    "advance deduct": {"prepayments": [{"id": "ADV-1", "uuid": "3cf5ee18-ee25-44ea-a444-2c37ba7f28be", "issue_date": "2026-11-01",
                       "issue_time": "10:00:00", "taxable": 50, "category": "S", "percent": 15}], "rounding": 0.03},
    "self-billed": {"flags": {"self_billed": 1}, "seller": {"name": "مورد", "vat": "300000000000003", "crn": "1010101010", "street": "Olaya",
                    "building_no": "1111", "additional_no": "5555", "district": "Olaya", "city": "Riyadh", "postal_code": "12222", "country": "SA"}},
    "self-billed credit": {"flags": {"self_billed": 1}, "subtype": "credit", "billing_references": ["PINV-1"], "instruction_note": "Return"},
    "retention note": {"note": "Retention 10% SAR 115.00 withheld until 2027-06-30. / محتجز ضمان 10% SAR 115.00 حتى 2027-06-30."},
    "zero-rated deduct": {"lines": [{"id": 1, "name": "Export", "qty": 1, "unit_price": 100, "tax_category": "Z", "tax_percent": 0,
                          "exemption_code": "VATEX-SA-32"}],
                          "prepayments": [{"id": "ADV-2", "taxable": 30, "category": "Z", "percent": 0, "exemption_code": "VATEX-SA-32",
                                           "issue_date": "2026-11-01", "issue_time": "09:00:00"}]},
}


def build(over, sign=True):
    d = dict(base); d.update(over)
    xml, t = ubl.build_unsigned(d)
    return (signer.sign(xml, t, d, key_pem, bst)["xml"], t) if sign else (xml, t)


def errors(xml, today=TODAY):
    return [i for i in rules.validate(xml, today=today) if i["level"] == "error"]


# ---- every scenario is clean
for name, over in SCEN.items():
    xml, t = build(over)
    issues = rules.validate(xml, today=TODAY)
    assert not issues, (name, issues)
# totals of the deduction scenario: payable = inclusive - prepaid + rounding
_, t = build(SCEN["advance deduct"])
assert abs(float(t["prepaid"]) - 57.5) < 0.001 and abs(float(t["payable"]) - (float(t["tax_inclusive"]) - 57.5 + 0.03)) < 0.001, t
# the ZATCA compliance samples are clean too
for i, d in enumerate(samples.sample_documents(seller, "1100"), 1):
    d["icv"], d["pih"] = i, PIH
    x, tt = ubl.build_unsigned(d)
    assert not rules.validate(signer.sign(x, tt, d, key_pem, bst)["xml"], today=TODAY), (d["type"], d["subtype"])
print("SCENARIOS OK")

# ---- the validator catches broken invoices
def codes(xml, today=TODAY):
    return {i["code"] for i in errors(xml, today)}

def tamper(xml, old, new):
    assert old in xml, old
    return xml.replace(old, new, 1)

plain, t = build({})
# 1. simplified invoice flagged as export
simp = [d for d in docs if d["type"] == "simplified"][0] if any(d.get("type") == "simplified" for d in docs) else None
if simp:
    d = dict(simp); d.update(icv=1, pih=PIH, flags={"export": 1})
    x, tt = ubl.build_unsigned(d)
    assert errors(signer.sign(x, tt, d, key_pem, bst)["xml"]), "simplified + export not caught"
# 1b. simplified invoice flagged as self-billed
if simp:
    d = dict(simp); d.update(icv=1, pih=PIH, flags={"self_billed": 1})
    x, tt = ubl.build_unsigned(d)
    assert "BR-KSA-31" in codes(signer.sign(x, tt, d, key_pem, bst)["xml"]), "simplified + self-billed not caught"
# 1c. export and self-billed together
x, _t = build({"flags": {"export": 1, "self_billed": 1}, "buyer": {"name": "Acme GmbH", "country": "DE", "street": "Main", "city": "Berlin"}})
assert errors(x), "export + self-billed not caught"
# 1d. the self-billed flag is the last KSA-2 position
assert ubl.transaction_code("standard", {"self_billed": 1}) == "0100001"
# 2. invoice dated in the future
assert errors(plain, today=datetime.date(2000, 1, 1)), "future date not caught"
# 3. credit note without a billing reference
d = dict(base); d.update(subtype="credit", instruction_note="Return", billing_references=[])
try:
    x, tt = ubl.build_unsigned(d)
    assert errors(signer.sign(x, tt, d, key_pem, bst)["xml"]), "credit without reference not caught"
except ValueError:
    pass  # the builder itself refuses it, which is also fine
# 4. tampered payable amount (BR-CO-16)
pay = f"{t['payable']:.2f}"
assert errors(tamper(plain, f'PayableAmount currencyID="SAR">{pay}<', 'PayableAmount currencyID="SAR">1.00<')), "payable not caught"
# 5. tampered VAT total
adv, ta = build(SCEN["advance deduct"])
assert errors(tamper(adv, f'PrepaidAmount currencyID="SAR">{ta["prepaid"]:.2f}<', 'PrepaidAmount currencyID="SAR">10.00<')), "BR-KSA-80 not caught"
# 6. bad seller building number
assert errors(tamper(plain, "<cbc:BuildingNumber>1234<", "<cbc:BuildingNumber>12<")), "building number not caught"
print("NEGATIVES OK")

# ---- pure helpers
assert flag_errors("simplified", {"export": 1}) == ["An export invoice must be a standard (B2B) invoice"]
assert flag_errors("standard", {"export": 1}) == []
assert flag_errors("standard", {"summary": 1}) and not flag_errors("standard", {"summary": 1, "_has_dates": 1})
p = prepayment_from_xml(build(SCEN["advance 386"])[0])
assert p["category"] == "S" and p["percent"] == 15 and p["categories"] >= 1 and p["taxable"] > 0, p

VAT, FREIGHT = "VAT 15% - C", "Freight - C"
ok = [{"idx": 1, "account": VAT, "charge_type": "On Net Total", "amount": 15}]
assert check_vat_rows(ok, {VAT}, {}) == []
after_charge = [{"idx": 1, "account": FREIGHT, "charge_type": "Actual", "amount": 20},
                {"idx": 2, "account": VAT, "charge_type": "On Previous Row Total", "amount": 18}]
assert check_vat_rows(after_charge, {VAT}, {FREIGHT: "S"}) == []
assert check_vat_rows(after_charge, {VAT}, {FREIGHT: "Z"}), "VAT on a zero-rated charge must be flagged"
assert check_vat_rows([{"idx": 1, "account": VAT, "charge_type": "Actual", "amount": 15}], {VAT}, {}), "Actual VAT not flagged"
print("HELPERS OK")
print("ALL OK")
