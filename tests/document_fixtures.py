"""可重复生成的最小合同原件。"""


def sample_docx():
    from io import BytesIO
    from docx import Document

    data = BytesIO()
    document = Document()
    document.add_heading("交货约定", level=1)
    document.add_paragraph("到货验收")
    document.add_paragraph("甲" * 2100 + "跨段前")
    document.add_paragraph("跨段后" + "乙" * 2100)
    cells = document.add_table(rows=1, cols=2).rows[0].cells
    cells[0].text, cells[1].text = "设备", "十台"
    document.add_paragraph("到货验收")
    document.save(data)
    return data.getvalue()


def sample_pdf(*, empty=False, scan=False, encrypted=False, text=None):
    # 构造可由标准 PDF 阅读器打开的文件，保留真实坐标、文本和页面对象。
    content = b"" if empty else b"""
0.8 w 70 585 m 270 585 l 270 625 l 70 625 l h S
170 585 m 170 625 l S
BT /F1 16 Tf 70 710 Td (Terms of Delivery) Tj
0 -32 Td (Accept delivery) Tj
0 -28 Td (Accept delivery) Tj ET
BT /F1 12 Tf 80 604 Td (Device) Tj ET
BT /F1 12 Tf 180 604 Td (Ten units) Tj ET
"""
    if text is not None:
        literal = text.encode("ascii").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
        content = b"BT /F1 14 Tf 70 710 Td (" + literal + b") Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
    ]
    tail = b""
    if scan:
        image = b"<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceGray /BitsPerComponent 8 /Length 1 >>"
        objects.append(image + b"\nstream\n\x80\nendstream")
        objects[2] = objects[2].replace(b"/Resources <<", b"/Resources << /XObject << /Im0 6 0 R >>")
        draw = b"q 500 0 0 700 50 50 cm /Im0 Do Q"
        objects[4] = b"<< /Length %d >>\nstream\n" % len(draw) + draw + b"\nendstream"
    if encrypted:
        objects.append(b"<< /Filter /Standard /V 1 /R 2 /P -4 /O <%s> /U <%s> >>" % (b"00" * 32, b"11" * 32))
        tail = b" /Encrypt 6 0 R /ID [<AABB> <AABB>]"
    data = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(b"%d 0 obj\n" % index + obj + b"\nendobj\n")
    xref = len(data)
    data.extend(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for offset in offsets[1:]:
        data.extend(b"%010d 00000 n \n" % offset)
    data.extend(b"trailer << /Size %d /Root 1 0 R%s >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, tail, xref))
    return bytes(data)
