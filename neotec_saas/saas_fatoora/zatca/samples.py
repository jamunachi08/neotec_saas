"""Compliance-check sample invoices sent automatically during onboarding. Pure Python."""

import uuid as uuidlib
from datetime import datetime, timedelta, timezone

KSA = timezone(timedelta(hours=3))


def sample_documents(seller: dict, invoice_types: str = "1100") -> list:
	"""Return the list of sample docs ZATCA needs to see before issuing a production CSID.

	invoice_types: 4-char flag string -> [standard, simplified, future, future].
	"""
	now = datetime.now(KSA)
	kinds = []
	if invoice_types[0:1] == "1":
		kinds.append("standard")
	if invoice_types[1:2] == "1":
		kinds.append("simplified")
	buyer_std = {
		"name": "Neotec Compliance Test Buyer",
		"vat": "399999999800003",
		"street": "Prince Sultan",
		"building_no": "2322",
		"additional_no": "8711",
		"district": "Al-Murabba",
		"city": "Riyadh",
		"postal_code": "23333",
		"country": "SA",
	}
	docs = []
	n = 0
	for kind in kinds:
		for sub in ("invoice", "credit", "debit"):
			n += 1
			docs.append(
				{
					"id": f"NF-CMP-{n:03d}",
					"uuid": str(uuidlib.uuid4()),
					"issue_date": now.strftime("%Y-%m-%d"),
					"issue_time": now.strftime("%H:%M:%S"),
					"type": kind,
					"subtype": sub,
					"currency": "SAR",
					"conversion_rate": 1,
					"billing_reference": "NF-CMP-001" if sub != "invoice" else None,
					"instruction_note": "Compliance check adjustment" if sub != "invoice" else None,
					"payment_means_code": "10",
					"supply_date": now.strftime("%Y-%m-%d"),
					"seller": seller,
					"buyer": buyer_std if kind == "standard" else {"name": "Walk-in Customer"},
					"lines": [
						{"id": 1, "name": "Compliance Item A", "qty": 2, "unit_price": 50, "tax_category": "S", "tax_percent": 15},
						{"id": 2, "name": "Compliance Item B", "qty": 1, "unit_price": 25.5, "tax_category": "S", "tax_percent": 15},
					],
				}
			)
	return docs
