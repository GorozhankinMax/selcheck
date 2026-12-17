import io
import gzip

import pytest
from PIL import Image
from reportlab.pdfgen.canvas import Canvas

from api.services.upload_size import compact
from tests.test_api import setup, cmd


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_image_size_and_orientation(fmt):
    source = Image.new("RGB", (1800, 1200), "blue")
    exif = Image.Exif()
    exif[274] = 6
    buf = io.BytesIO()
    source.save(buf, fmt, quality=98, compress_level=0, exif=exif)
    original = buf.getvalue()
    result = compact(original, Image.MIME[fmt], product=True)
    assert len(result) < len(original)
    with Image.open(io.BytesIO(result)) as saved:
        assert saved.size == (600, 900)
        assert saved.format == fmt
        assert saved.getexif().get(274, 1) == 1


def test_png_document_keeps_text_pixels_and_alpha():
    source = Image.new("RGBA", (256, 256), (55, 66, 77, 12))
    buf = io.BytesIO()
    source.save(buf, "PNG", compress_level=0)
    result = compact(buf.getvalue(), "image/png")
    assert len(result) < len(buf.getvalue())
    assert Image.open(io.BytesIO(result)).tobytes() == source.tobytes()


def test_pdf_storage_roundtrip(setup, monkeypatch):
    from api import main
    objects = {}

    class Storage:
        def put_object(self, **kw):
            objects[kw["Key"]] = kw["Body"]

        def get_object(self, **kw):
            return {"Body": io.BytesIO(objects[kw["Key"]])}

    monkeypatch.setattr(main, "storage", Storage)
    monkeypatch.setenv("S3_BUCKET", "test")
    client, headers, _, _ = setup
    eid = cmd(client, headers, "expense.create", {"amount":"100","category":"Прочее"}).json()["id"]
    buf = io.BytesIO()
    pdf = Canvas(buf, pageCompression=0)
    for i in range(50):
        pdf.drawString(10, 800-i*12, "SelCheck invoice " + str(i))
    pdf.save()
    data = buf.getvalue()
    for parent, path in [(f"expenses/{eid}", "documents"), ("shipments/1", "shipment-documents")]:
        r = client.post(f"/api/{parent}/document", headers=headers, files={"file":("a.pdf",data)})
        assert r.status_code == 200
        doc = r.json()
        assert doc["size"] < len(data)
        assert gzip.decompress(objects[doc["key"]]) == data
        download = client.get(f"/api/{path}/{doc['id']}", headers=headers)
        assert download.headers["content-type"] == "application/pdf"
        assert download.content == data
