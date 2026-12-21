"""OCR engine adapter (Tesseract via pytesseract).

The rest of the system depends only on ``OcrEngine.read`` and ``OcrResult``,
so the engine can be swapped (e.g. for a cloud OCR API) without touching the
parser or the web layer.
"""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np
import pytesseract


class OcrUnavailableError(RuntimeError):
    """Raised when the OCR engine is not installed or not reachable."""


@dataclass
class OcrLine:
    text: str
    confidence: float  # 0-100 mean word confidence
    height: float      # mean word height in px (bigger = more prominent)
    top: int
    left: int
    right: int = 0


@dataclass
class OcrResult:
    lines: list[OcrLine] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines)

    @property
    def mean_confidence(self) -> float:
        words = [(len(ln.text), ln.confidence) for ln in self.lines if ln.text.strip()]
        total = sum(n for n, _ in words)
        return round(sum(n * c for n, c in words) / total, 1) if total else 0.0

    @property
    def quality(self) -> float:
        """Ranking score used to choose between pre-processing variants."""
        alnum = sum(ch.isalnum() for ch in self.text)
        return self.mean_confidence * min(alnum, 400) / 400


class OcrEngine(Protocol):
    def read(self, image: np.ndarray) -> OcrResult: ...


class TesseractEngine:
    def __init__(self, cmd: str | None = None, lang: str = "eng", psm: int = 11):
        if cmd:
            pytesseract.pytesseract.tesseract_cmd = cmd
        self.lang, self.psm = lang, psm

    @staticmethod
    def available(cmd: str | None = None) -> bool:
        return shutil.which(cmd or "tesseract") is not None or bool(cmd and os.path.isfile(cmd))

    def read(self, image: np.ndarray) -> OcrResult:
        try:
            data = pytesseract.image_to_data(
                image, lang=self.lang, config=f"--oem 1 --psm {self.psm}",
                output_type=pytesseract.Output.DICT,
            )
        except (pytesseract.TesseractNotFoundError, FileNotFoundError) as exc:
            raise OcrUnavailableError(
                "The OCR engine (Tesseract) is not installed on the server. See README > Installing Tesseract."
            ) from exc

        groups: dict[tuple, list[int]] = {}
        for i, word in enumerate(data["text"]):
            if not word.strip() or float(data["conf"][i]) < 0:
                continue
            key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
            groups.setdefault(key, []).append(i)

        lines = []
        for idx in groups.values():
            idx.sort(key=lambda i: data["left"][i])
            # In sparse mode Tesseract may put distant words on one "line": split on big gaps.
            segments, current = [], [idx[0]]
            for prev, cur in zip(idx, idx[1:]):
                gap = data["left"][cur] - (data["left"][prev] + data["width"][prev])
                if gap > 3.0 * max(data["height"][prev], data["height"][cur]):
                    segments.append(current)
                    current = []
                current.append(cur)
            segments.append(current)
            for seg in segments:
                text = " ".join(data["text"][i] for i in seg).strip()
                if not text:
                    continue
                lines.append(OcrLine(
                    text=text,
                    confidence=float(np.mean([float(data["conf"][i]) for i in seg])),
                    height=float(np.mean([data["height"][i] for i in seg])),
                    top=min(data["top"][i] for i in seg),
                    left=min(data["left"][i] for i in seg),
                    right=max(data["left"][i] + data["width"][i] for i in seg),
                ))
        lines.sort(key=lambda ln: (round(ln.top / 12), ln.left))
        return OcrResult(lines=_merge_same_row(lines))


def _merge_same_row(lines: list[OcrLine]) -> list[OcrLine]:
    """Join fragments that sit on the same visual row and are close together."""
    merged: list[OcrLine] = []
    for ln in lines:
        if merged:
            last = merged[-1]
            same_row = abs(last.top - ln.top) < 0.5 * max(last.height, ln.height)
            close = -0.5 * last.height <= ln.left - last.right < 1.6 * max(last.height, ln.height)
            if same_row and close and abs(last.height - ln.height) < 0.35 * max(last.height, ln.height):
                n1, n2 = len(last.text), len(ln.text)
                merged[-1] = OcrLine(
                    text=f"{last.text} {ln.text}",
                    confidence=(last.confidence * n1 + ln.confidence * n2) / (n1 + n2),
                    height=(last.height + ln.height) / 2,
                    top=min(last.top, ln.top), left=last.left, right=ln.right,
                )
                continue
        merged.append(ln)
    return merged
