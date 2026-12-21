"""Offline checks for v1.4.2: exact lengths and characters for VAT, CR/IDs and the national address,
for both buyer and seller."""
import datetime, os, sys, types

fr = types.ModuleType("frappe")
fr._ = lambda s, *a, **k: s
fr.whitelist = lambda *a, **k: (lambda f: f)
u = types.ModuleType("frappe.utils")
u.cint = lambda x: int(float(x or 0))
u.flt = lambda x, p=None: round(float(x or 0), p) if p is not None else float(x or 0)
for n in ("add_days", "add_to_date", "getdate", "now_datetime", "nowdate", "get_datetime", "get_time"):
    setattr(u, n, lambda *a, **k: None)
pw = types.ModuleType("frappe.utils.password")
pw.decrypt = pw.encrypt = lambda x: x
fr.utils = u
sys.modules.update({"frappe": fr, "frappe.utils": u, "frappe.utils.password": pw})
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from neotec_saas.saas_fatoora.ksa_data import address_errors, digits, normalize_number, party_id_error, vat_error
from neotec_saas.saas_fatoora.scenarios import seller_errors
from neotec_saas.saas_fatoora.utils import is_valid_vat
from neotec_saas.saas_fatoora.zatca import rules, samples, ubl

# ---- exactly n ASCII digits: no fewer, no more, nothing else
assert digits("1234", 4)
for bad in ("123", "12345", "12a4", "12 4", " 1234", "1234 ", "١٢٣٤", "12-4", "", None):
    assert not digits(bad, 4), repr(bad)
assert digits("12345", 5) and not digits("1234", 5) and not digits("123456", 5)
# Arabic-Indic and Persian digits and spaces are converted on save, then checked
assert normalize_number("١٢٣٤") == "1234" and normalize_number("۱۲ ۳۴") == "1234" and normalize_number(" 12 34 ") == "1234"
print("DIGITS OK")

# ---- VAT: exactly 15 ASCII digits, first and last 3
ok = "310789713900003"
assert vat_error(ok) is None and is_valid_vat(ok)
for bad in ("31078971390003", "3107897139000033", "210789713900003", "310789713900002", "31078971390000A", "3107 8971390003",
            "٣١٠٧٨٩٧١٣٩٠٠٠٠٣", "", None):
    assert vat_error(bad), repr(bad)
    assert not is_valid_vat(bad or ""), repr(bad)
assert "14" in vat_error("31078971390003")       # tells the user how many characters it has
print("VAT OK")

# ---- CR and other IDs
assert party_id_error("CRN", "1010619271") is None
for bad in ("101061927", "10106192711", "101061927A", "1010 61927", "١٠١٠٦١٩٢٧١"):
    assert party_id_error("CRN", bad), bad
assert party_id_error("NAT", "1012345678") is None and party_id_error("NAT", "2012345678")
assert party_id_error("IQA", "2012345678") is None and party_id_error("IQA", "1012345678")
assert party_id_error("700", "7012345678") is None and party_id_error("700", "701234567")
assert party_id_error("PAS", "A1234567") is None and party_id_error("PAS", "A123 4567") and party_id_error("OTH", "AB-12")
print("IDS OK")

# ---- national address, every part exact
full = {"street": "Al Diyafah", "building_no": "4222", "additional_no": "6829", "district": "Al Raed", "city": "Riyadh", "postal_code": "12352"}
assert address_errors(full) == []
for key, bad in (("building_no", "422"), ("building_no", "42222"), ("building_no", "٤٢٢٢"), ("additional_no", "682"), ("additional_no", "68290"),
                 ("additional_no", "68a9"), ("postal_code", "1235"), ("postal_code", "123521"), ("postal_code", "1235 ")):
    assert len(address_errors(dict(full, **{key: bad}))) == 1, (key, bad)
print("ADDRESS OK")

# ---- self-billing supplier as seller: VAT, CR, address all exact
sup = dict(full, name="مورد", vat="300000000000003", crn="1010101010", crn_scheme="CRN")
assert seller_errors(sup) == []
assert seller_errors(dict(sup, crn="101010101")) and seller_errors(dict(sup, crn="")) and seller_errors(dict(sup, vat="30000000000003"))
# on a self-billed invoice our company is the buyer: its additional number must come along
from neotec_saas.saas_fatoora import mapper
dev = types.SimpleNamespace(seller_name="Neotec", seller_name_ar="نيوتك", vat_number="310789713900003", crn="1010619271", crn_scheme="CRN",
    street="Al Diyafah", building_no="4222", additional_no="6829", district="Al Raed", city="Riyadh", postal_code="12352")
dev.get = lambda k, d=None: getattr(dev, k, d)
b = mapper.buyer_from_device(dev)
assert b["additional_no"] == "6829" and address_errors(b) == [], b
print("SUPPLIER OK")

# ---- the pre-send XML check, seller and buyer
TODAY = datetime.date(2030, 1, 1)
seller = dict(full, name="شركة", vat="310789713900003", crn="1010619271", crn_scheme="CRN", country="SA")
docs = samples.sample_documents(seller, "1100")
PIH = "NWZlY2ViNjZmZmM4NmYzOGQ5NTI3ODZjNmQ2OTZjNzljMmRiYzIzOWRkNGU5MWI0NjcyOWQ3M2EyN2ZiNTdlOQ=="
std = dict([d for d in docs if d["type"] == "standard" and d["subtype"] == "invoice"][0], icv=1, pih=PIH)
simp = dict([d for d in docs if d["type"] == "simplified" and d["subtype"] == "invoice"][0], icv=1, pih=PIH)

def codes(d):
    x, _t = ubl.build_unsigned(d)
    x = x.replace("__QR__", "AQ==")
    return {i["code"] for i in rules.validate(x, today=TODAY) if i["level"] == "error"}

base = codes(std)
assert codes(dict(std, seller=dict(seller, crn="101061927"))) - base == {"BR-KSA-08"}
assert codes(dict(std, seller=dict(seller, crn=None))) - base == {"BR-KSA-08"}
assert codes(dict(std, seller=dict(seller, vat="31078971390003"))) - base >= {"BR-KSA-39"}
assert codes(dict(std, seller=dict(seller, additional_no="682"))) - base == {"NF-ADDITIONAL"}
assert codes(dict(std, buyer=dict(std["buyer"], vat="3999999998000031"))) - base >= {"BR-KSA-44"}
assert codes(dict(std, buyer=dict(std["buyer"], building_no="232"))) - base == {"BR-KSA-37"}
assert codes(dict(std, buyer=dict(std["buyer"], postal_code="2333"))) - base == {"BR-KSA-67"}
assert codes(dict(std, buyer=dict(std["buyer"], additional_no=None))) - base == {"NF-ADDITIONAL"}
assert codes(dict(std, buyer=dict(std["buyer"], vat=None, id="10123", id_scheme="NAT"))) - base == {"BR-KSA-14"}
# simplified: no address needed, but an address that is sent must be exact
sb = codes(simp)
assert codes(dict(simp, buyer={"name": "Walk-in"})) - sb == set()
assert codes(dict(simp, buyer={"name": "X", "street": "S", "building_no": "308", "city": "Riyadh", "postal_code": "14251", "country": "SA"})) - sb == {"BR-KSA-37"}
print("XML CHECK OK")
print("ALL OK")
