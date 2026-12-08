"""ZATCA TLV QR payloads (Phase 1: tags 1-5, Phase 2: tags 1-9). Pure Python."""

import base64


def _tlv(tag: int, value) -> bytes:
	if isinstance(value, str):
		value = value.encode("utf-8")
	if len(value) > 255:
		raise ValueError(f"QR tag {tag} value too long ({len(value)} bytes)")
	return bytes([tag, len(value)]) + value


def phase1_qr(seller_name: str, vat_number: str, timestamp: str, total_with_vat: str, vat_total: str) -> str:
	data = (
		_tlv(1, seller_name)
		+ _tlv(2, vat_number)
		+ _tlv(3, timestamp)
		+ _tlv(4, total_with_vat)
		+ _tlv(5, vat_total)
	)
	return base64.b64encode(data).decode()


def phase2_qr(
	seller_name: str,
	vat_number: str,
	timestamp: str,
	total_with_vat: str,
	vat_total: str,
	invoice_hash_b64: str,
	signature_b64: str,
	public_key_der: bytes,
	certificate_signature: bytes = None,
) -> str:
	data = (
		_tlv(1, seller_name)
		+ _tlv(2, vat_number)
		+ _tlv(3, timestamp)
		+ _tlv(4, total_with_vat)
		+ _tlv(5, vat_total)
		+ _tlv(6, invoice_hash_b64)
		+ _tlv(7, signature_b64)
		+ _tlv(8, public_key_der)
	)
	if certificate_signature:
		data += _tlv(9, certificate_signature)
	return base64.b64encode(data).decode()


def decode(qr_b64: str) -> dict:
	raw = base64.b64decode(qr_b64)
	out, i = {}, 0
	while i < len(raw):
		tag, length = raw[i], raw[i + 1]
		val = raw[i + 2 : i + 2 + length]
		out[tag] = val
		i += 2 + length
	return out
