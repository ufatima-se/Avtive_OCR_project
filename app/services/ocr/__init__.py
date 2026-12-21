"""Card Scanner use case: image bytes in, structured contact fields out."""
from __future__ import annotations

import time
from dataclasses import dataclass

from flask import current_app

from .engine import OcrResult, OcrUnavailableError, TesseractEngine
from .parser import ParsedCard, parse_card
from .preprocess import InvalidImageError, decode_image, prepare
from .vcard import to_vcard

__all__ = ["CardScanner", "ScanOutcome", "InvalidImageError", "OcrUnavailableError", "to_vcard"]


@dataclass
class ScanOutcome:
    card: ParsedCard
    ocr_confidence: float
    card_detected: bool
    variant: str
    elapsed_ms: int

    def to_dict(self) -> dict:
        data = self.card.to_dict()
        data.update(ocr_confidence=self.ocr_confidence, card_detected=self.card_detected,
                    variant=self.variant, elapsed_ms=self.elapsed_ms)
        return data


class CardScanner:
    """Facade over pre-processing, OCR and parsing."""

    VARIANTS = ("gray", "adaptive", "otsu")

    def __init__(self, engine=None, max_pixels: int | None = None):
        cfg = current_app.config
        self.engine = engine or TesseractEngine(cmd=cfg.get("TESSERACT_CMD"), lang=cfg.get("OCR_LANG", "eng"))
        self.max_pixels = max_pixels or cfg["OCR_MAX_PIXELS"]

    def scan(self, data: bytes) -> ScanOutcome:
        started = time.perf_counter()
        prepared = prepare(decode_image(data, self.max_pixels))
        best: tuple[str, OcrResult] | None = None
        for name in self.VARIANTS:
            result = self.engine.read(prepared.variants[name])
            if best is None or result.quality > best[1].quality:
                best = (name, result)
            if result.mean_confidence >= 88 and len(result.lines) >= 4:
                break  # good enough – skip the remaining variants
        name, result = best
        return ScanOutcome(
            card=parse_card(result.lines),
            ocr_confidence=result.mean_confidence,
            card_detected=prepared.card_detected,
            variant=name,
            elapsed_ms=int((time.perf_counter() - started) * 1000),
        )
