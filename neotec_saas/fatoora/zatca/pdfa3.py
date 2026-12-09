"""Embed the invoice XML into a PDF as a PDF/A-3 associated file. Pure Python (pypdf).

Adds: the XML as an embedded file with AFRelationship=Alternative, the catalog /AF
array, and XMP metadata declaring PDF/A-3B. The visual PDF comes from the print
format; full PDF/A conformance also depends on the renderer (fonts, colour profile).
"""

import io
from datetime import datetime, timezone

from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DecodedStreamObject, NameObject, TextStringObject

XMP = """<?xpacket begin="﻿" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about="" xmlns:pdfaid="http://www.aiim.org/pdfa/ns/id/">
   <pdfaid:part>3</pdfaid:part>
   <pdfaid:conformance>B</pdfaid:conformance>
  </rdf:Description>
  <rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/">
   <dc:title><rdf:Alt><rdf:li xml:lang="x-default">{title}</rdf:li></rdf:Alt></dc:title>
  </rdf:Description>
  <rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/">
   <xmp:CreateDate>{now}</xmp:CreateDate>
   <xmp:CreatorTool>Neotec SaaS Hub</xmp:CreatorTool>
  </rdf:Description>
 </rdf:RDF>
</x:xmpmeta>
<?xpacket end="w"?>"""


def embed_xml(pdf_bytes: bytes, xml_bytes: bytes, xml_name: str, title: str = "Tax Invoice") -> bytes:
	writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf_bytes)))
	writer.add_attachment(xml_name, xml_bytes)

	# find the file specification we just added and mark it as the invoice's XML alternative
	names = writer._root_object["/Names"]["/EmbeddedFiles"]["/Names"]
	spec_ref = None
	for i in range(0, len(names), 2):
		if str(names[i]) == xml_name:
			spec_ref = names[i + 1]
	spec = spec_ref.get_object()
	spec[NameObject("/AFRelationship")] = NameObject("/Alternative")
	spec[NameObject("/Desc")] = TextStringObject("ZATCA UBL 2.1 invoice XML")
	ef = spec["/EF"]["/F"].get_object()
	ef[NameObject("/Subtype")] = NameObject("/text#2Fxml")
	writer._root_object[NameObject("/AF")] = ArrayObject([spec_ref])

	meta = DecodedStreamObject()
	meta.set_data(
		XMP.format(
			title=title.replace("&", "&amp;").replace("<", "&lt;"),
			now=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
		).encode("utf-8")
	)
	meta.update({NameObject("/Type"): NameObject("/Metadata"), NameObject("/Subtype"): NameObject("/XML")})
	writer._root_object[NameObject("/Metadata")] = writer._add_object(meta)
	writer.add_metadata({"/Title": title, "/Producer": "Neotec SaaS Hub"})

	out = io.BytesIO()
	writer.write(out)
	return out.getvalue()


def read_embedded(pdf_bytes: bytes) -> dict:
	reader = PdfReader(io.BytesIO(pdf_bytes))
	return {name: data[0] for name, data in reader.attachments.items()}
