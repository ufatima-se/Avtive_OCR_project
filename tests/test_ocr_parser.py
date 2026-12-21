"""Field extraction from OCR lines (no OCR engine needed)."""
import pytest

from app.services.ocr.engine import OcrLine, OcrResult
from app.services.ocr.parser import normalise_phone, parse_card
from app.services.ocr.vcard import to_vcard


def lines(*texts, conf=92.0):
    return [OcrLine(text=t, confidence=conf, height=40 if i == 1 else 24, top=i * 50, left=10, right=400)
            for i, t in enumerate(texts)]


def values(card):
    return {k: f.value for k, f in card.fields.items()}


def test_typical_pakistani_card():
    card = parse_card(lines("Northwind Technologies (Pvt) Ltd", "Bilal Ahmed", "Chief Executive Officer",
                            "Tel: +92 51 8765432", "Cell: 0321-7654321", "bilal@northwind.com.pk",
                            "Plot 45, Blue Area, Islamabad"))
    v = values(card)
    assert v["full_name"] == "Bilal Ahmed"
    assert v["job_title"] == "Chief Executive Officer"
    assert v["company"] == "Northwind Technologies (Pvt) Ltd"
    assert v["phone"] == "+92 51 8765432"
    assert v["mobile"] == "+92 321 7654321"
    assert v["email"] == "bilal@northwind.com.pk"
    assert "Blue Area" in v["address"]


def test_ocr_confusions_are_corrected():
    card = parse_card(lines("ZAIN RAZA", "Software Engineer", "zain.raza © codecraft . io", "M: 03OO-12345G7", "www.codecraft.io"))
    v = values(card)
    assert v["email"] == "zain.raza@codecraft.io"
    assert v["full_name"] == "Zain Raza"
    assert v["website"] == "www.codecraft.io"
    assert v["company"] == "Codecraft"  # derived from the domain, flagged with low confidence
    assert card.fields["company"].confidence < 0.5


def test_fax_numbers_are_ignored():
    v = values(parse_card(lines("Hina Shah", "Director", "Fax: +92 51 1112223", "Ph: +92 51 9998887")))
    assert v["phone"] == "+92 51 9998887"


def test_linkedin_and_free_mail_domain():
    v = values(parse_card(lines("Sara Malik", "Marketing Manager", "saramalik@gmail.com", "linkedin.com/in/saramalik")))
    assert v["linkedin"] == "https://linkedin.com/in/saramalik"
    assert v["company"] == ""  # gmail is not a company


def test_empty_input():
    card = parse_card([])
    assert all(not f.value for f in card.fields.values())


@pytest.mark.parametrize("raw,expected", [
    ("+92 300 1234567", "+92 300 1234567"),
    ("0300-1234567", "+92 300 1234567"),
    ("0092 321 7654321", "+92 321 7654321"),
    ("+92-51-8765432", "+92 51 8765432"),
    ("051 8765432", "+92 51 8765432"),
    ("+1 415 555 0100", "+14155550100"),
    ("12345", None),
])
def test_phone_normalisation(raw, expected):
    assert normalise_phone(raw) == expected


def test_vcard_escapes_special_characters():
    vcf = to_vcard({"full_name": "Ayesha Khan", "company": "Pixel, Nest; Studio", "email": "a@b.pk"})
    assert "BEGIN:VCARD" in vcf and "END:VCARD" in vcf
    assert "N:Khan;Ayesha;;;" in vcf
    assert "ORG:Pixel\\, Nest\\; Studio" in vcf
    assert vcf.endswith("\r\n")


def test_result_quality_prefers_confident_text():
    good = OcrResult(lines=lines("Ayesha Khan", "Designer", conf=90))
    bad = OcrResult(lines=lines("A$#a K~n", conf=40))
    assert good.quality > bad.quality
