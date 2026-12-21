"""End-to-end OCR through the API using generated card images (needs Tesseract)."""
import io
import shutil
import sys
from pathlib import Path

import cv2
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from make_sample_cards import CARDS, as_photo, render_card  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("tesseract") is None, reason="Tesseract OCR not installed")


def png_bytes(img):
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def scan(client, data, name="card.png"):
    return client.post("/api/ocr/scan", data={"image": (io.BytesIO(data), name)}, content_type="multipart/form-data")


@pytest.mark.parametrize("spec", CARDS, ids=[c["file"] for c in CARDS])
def test_sample_cards_are_read_correctly(client, spec):
    res = scan(client, png_bytes(render_card(spec)))
    assert res.status_code == 200, res.get_json()
    fields = {k: v["value"] for k, v in res.get_json()["fields"].items()}
    assert fields["full_name"] == spec["name"]
    assert fields["job_title"] == spec["title"]
    assert fields["company"] == spec["company"]
    assert fields["email"] and fields["email"] in " ".join(spec["lines"])
    assert res.get_json()["ocr_confidence"] > 80


def test_angled_photo_is_detected_and_straightened(client):
    ok, jpg = cv2.imencode(".jpg", as_photo(render_card(CARDS[0])))
    res = scan(client, jpg.tobytes(), "photo.jpg")
    data = res.get_json()
    assert data["card_detected"] is True
    assert data["fields"]["full_name"]["value"] == "Ayesha Khan"
    assert data["fields"]["mobile"]["value"] == "+92 300 1234567"


def test_rejects_wrong_type_and_fake_images(client):
    assert scan(client, b"%PDF-1.4", "card.pdf").status_code == 415
    assert scan(client, b"not really a png", "card.png").status_code == 422


def test_rejects_tiny_images(client):
    from PIL import Image
    assert scan(client, png_bytes(Image.new("RGB", (100, 60), "white"))).status_code == 422


def test_blank_image_returns_warning(client):
    from PIL import Image
    res = scan(client, png_bytes(Image.new("RGB", (900, 500), "white")))
    assert res.status_code == 200 and "warning" in res.get_json()


def test_missing_file(client):
    assert client.post("/api/ocr/scan", data={}, content_type="multipart/form-data").status_code == 400


def test_oversized_upload_is_refused(client):
    res = scan(client, b"0" * (9 * 1024 * 1024), "big.png")
    assert res.status_code == 413
