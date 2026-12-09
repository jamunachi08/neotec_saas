"""Saudi units of measure with Arabic names and UN/ECE Rec 20 codes (sent to ZATCA as unitCode)."""

import frappe

# (ERPNext UOM name, Arabic name, UN/ECE code, whole number)
SAUDI_UOMS = [
	("Nos", "عدد", "C62", 1),
	("Unit", "وحدة", "C62", 1),
	("Piece", "قطعة", "H87", 1),
	("Box", "علبة", "BX", 1),
	("Carton", "كرتون", "CT", 1),
	("Pack", "عبوة", "PK", 1),
	("Pair", "زوج", "PR", 1),
	("Set", "طقم", "SET", 1),
	("Dozen", "دزينة", "DZN", 1),
	("Bottle", "زجاجة", "BO", 1),
	("Bag", "كيس", "BG", 1),
	("Roll", "لفة", "RO", 1),
	("Kg", "كيلوجرام", "KGM", 0),
	("Gram", "جرام", "GRM", 0),
	("Tonne", "طن", "TNE", 0),
	("Litre", "لتر", "LTR", 0),
	("Millilitre", "مليلتر", "MLT", 0),
	("Gallon", "جالون", "GLL", 0),
	("Meter", "متر", "MTR", 0),
	("Centimeter", "سنتيمتر", "CMT", 0),
	("Millimeter", "مليمتر", "MMT", 0),
	("Square Meter", "متر مربع", "MTK", 0),
	("Cubic Meter", "متر مكعب", "MTQ", 0),
	("Hour", "ساعة", "HUR", 0),
	("Day", "يوم", "DAY", 0),
	("Week", "أسبوع", "WEE", 0),
	("Month", "شهر", "MON", 0),
	("Year", "سنة", "ANN", 0),
	("Trip", "رحلة", "E54", 1),
	("Service", "خدمة", "E48", 1),
]


def ensure_saudi_uoms():
	if not frappe.db.exists("DocType", "UOM") or not frappe.db.has_column("UOM", "fatoora_unit_code"):
		return
	for name, ar, code, whole in SAUDI_UOMS:
		if frappe.db.exists("UOM", name):
			if not frappe.db.get_value("UOM", name, "fatoora_unit_code"):
				frappe.db.set_value("UOM", name, "fatoora_unit_code", code, update_modified=False)
		else:
			frappe.get_doc(
				{"doctype": "UOM", "uom_name": name, "must_be_whole_number": whole, "fatoora_unit_code": code}
			).insert(ignore_permissions=True)
		if frappe.db.exists("DocType", "Translation") and not frappe.db.exists(
			"Translation", {"source_text": name, "language": "ar"}
		):
			frappe.get_doc(
				{"doctype": "Translation", "language": "ar", "source_text": name, "translated_text": ar}
			).insert(ignore_permissions=True)


def unit_code(uom: str | None) -> str:
	if not uom:
		return "PCE"
	try:
		return frappe.get_cached_value("UOM", uom, "fatoora_unit_code") or "PCE"
	except Exception:
		return "PCE"
