"""Generate fictional business-card images for demos and automated tests.

Usage:  python scripts/make_sample_cards.py [output_dir]
All people, companies and numbers are invented.
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONT_DIRS = [Path("/usr/share/fonts"), Path("C:/Windows/Fonts"), Path("/Library/Fonts"), Path("/System/Library/Fonts")]

CARDS = [
    {
        "file": "card_light_designer.png",
        "bg": (255, 255, 255), "fg": (21, 54, 59), "accent": (15, 178, 135),
        "name": "Ayesha Khan", "title": "Senior Product Designer", "company": "Pixel Nest Studio",
        "lines": ["+92 300 1234567", "ayesha.khan@pixelnest.pk", "www.pixelnest.pk",
                  "Office 12, NSTP, NUST H-12, Islamabad"],
    },
    {
        "file": "card_dark_ceo.png",
        "bg": (16, 74, 100), "fg": (255, 255, 255), "accent": (245, 181, 27),
        "name": "Bilal Ahmed", "title": "Chief Executive Officer", "company": "Northwind Technologies (Pvt) Ltd",
        "lines": ["Tel: +92 51 8765432", "Cell: 0321-7654321", "bilal@northwind.com.pk",
                  "Plot 45, Blue Area, Islamabad"],
    },
    {
        "file": "card_marketing.png",
        "bg": (247, 247, 247), "fg": (10, 62, 148), "accent": (235, 87, 87),
        "name": "Sara Malik", "title": "Marketing Manager", "company": "Crescent Foods",
        "lines": ["Mobile: +92 333 5551234", "sara.malik@crescentfoods.com",
                  "linkedin.com/in/saramalik", "22 Main Boulevard, Gulberg III, Lahore"],
    },
]


def font(bold: bool, size: int) -> ImageFont.FreeTypeFont:
    names = ["DejaVuSans-Bold.ttf", "arialbd.ttf", "Arial Bold.ttf"] if bold else \
        ["DejaVuSans.ttf", "arial.ttf", "Arial.ttf"]
    for d in FONT_DIRS:
        for n in names:
            hits = list(d.rglob(n)) if d.exists() else []
            if hits:
                return ImageFont.truetype(str(hits[0]), size)
    return ImageFont.load_default()


def render_card(spec: dict, width: int = 1050, height: int = 600) -> Image.Image:
    img = Image.new("RGB", (width, height), spec["bg"])
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, 18, height], fill=spec["accent"])
    d.text((70, 60), spec["company"], font=font(True, 34), fill=spec["accent"])
    d.text((70, 170), spec["name"], font=font(True, 62), fill=spec["fg"])
    d.text((70, 250), spec["title"], font=font(False, 34), fill=spec["fg"])
    y = 345
    for line in spec["lines"]:
        d.text((70, y), line, font=font(False, 30), fill=spec["fg"])
        y += 52
    return img


def as_photo(card: Image.Image) -> np.ndarray:
    """Place the card on a textured desk at an angle, like a phone photo."""
    rng = np.random.default_rng(7)
    desk = np.full((1300, 1700, 3), (96, 120, 140), np.uint8)
    desk = cv2.add(desk, rng.integers(0, 25, desk.shape, dtype=np.uint8))
    src = cv2.cvtColor(np.asarray(card), cv2.COLOR_RGB2BGR)
    h, w = src.shape[:2]
    dst = np.float32([[300, 260], [1380, 330], [1330, 980], [250, 900]])
    m = cv2.getPerspectiveTransform(np.float32([[0, 0], [w, 0], [w, h], [0, h]]), dst)
    warped = cv2.warpPerspective(src, m, (desk.shape[1], desk.shape[0]))
    mask = cv2.warpPerspective(np.full((h, w), 255, np.uint8), m, (desk.shape[1], desk.shape[0]))
    desk[mask > 0] = warped[mask > 0]
    return cv2.GaussianBlur(desk, (3, 3), 0)


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for spec in CARDS:
        render_card(spec).save(out / spec["file"])
    cv2.imwrite(str(out / "card_photo_angled.jpg"), as_photo(render_card(CARDS[0])), [cv2.IMWRITE_JPEG_QUALITY, 88])
    print(f"Sample cards written to {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "samples")
