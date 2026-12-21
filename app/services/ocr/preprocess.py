"""Image pre-processing for business-card OCR (OpenCV).

Steps: safe decoding -> EXIF orientation -> card detection and perspective
correction -> resize to OCR-friendly resolution -> grayscale, contrast
(CLAHE) and denoising -> light/dark polarity fix -> binarisation -> deskew.
Several variants are produced; the OCR stage keeps whichever reads best.
"""
from __future__ import annotations

import io
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

TARGET_LONG_SIDE = 1800


class InvalidImageError(ValueError):
    """Raised when the upload is not a readable image."""


@dataclass
class PreparedImage:
    variants: dict[str, np.ndarray]  # name -> single-channel uint8 image
    card_detected: bool
    width: int
    height: int


def decode_image(data: bytes, max_pixels: int) -> np.ndarray:
    """Decode bytes to a BGR array, honouring EXIF rotation. Rejects non-images."""
    if not data:
        raise InvalidImageError("The file is empty.")
    Image.MAX_IMAGE_PIXELS = max_pixels
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.verify()  # structural check of the file content
        with Image.open(io.BytesIO(data)) as img:
            if img.format not in {"JPEG", "PNG", "WEBP", "MPO"}:
                raise InvalidImageError("Please upload a JPG, PNG or WEBP photo.")
            img = ImageOps.exif_transpose(img).convert("RGB")
            rgb = np.asarray(img)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise InvalidImageError("We couldn't read that file as an image.") from exc
    if min(rgb.shape[:2]) < 200:
        raise InvalidImageError("The image is too small. Please use a photo at least 600 px wide.")
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def _order_corners(pts: np.ndarray) -> np.ndarray:
    pts = pts.reshape(4, 2).astype("float32")
    s, d = pts.sum(axis=1), np.diff(pts, axis=1).ravel()
    return np.array([pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]], dtype="float32")


def detect_card(bgr: np.ndarray) -> np.ndarray | None:
    """Find the card outline in a photo and return a flattened, top-down crop."""
    h, w = bgr.shape[:2]
    scale = 800 / max(h, w)
    small = cv2.resize(bgr, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else bgr
    scale = min(scale, 1.0)
    gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (5, 5), 0)
    edges = cv2.dilate(cv2.Canny(gray, 40, 140), np.ones((3, 3), np.uint8), iterations=2)
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    area_total = small.shape[0] * small.shape[1]
    for c in sorted(contours, key=cv2.contourArea, reverse=True)[:5]:
        area = cv2.contourArea(c)
        if area < 0.2 * area_total or area > 0.97 * area_total:
            continue
        approx = cv2.approxPolyDP(c, 0.02 * cv2.arcLength(c, True), True)
        if len(approx) != 4:
            continue
        tl, tr, br, bl = _order_corners(approx / scale)
        width = int(max(np.linalg.norm(br - bl), np.linalg.norm(tr - tl)))
        height = int(max(np.linalg.norm(tr - br), np.linalg.norm(tl - bl)))
        if width < 150 or height < 80:
            continue
        dst = np.array([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], dtype="float32")
        matrix = cv2.getPerspectiveTransform(np.array([tl, tr, br, bl]), dst)
        warped = cv2.warpPerspective(bgr, matrix, (width, height))
        if height > width * 1.15:  # portrait card or sideways photo: keep text horizontal
            warped = cv2.rotate(warped, cv2.ROTATE_90_CLOCKWISE)
        return warped
    return None


def _resize(img: np.ndarray) -> np.ndarray:
    h, w = img.shape[:2]
    scale = TARGET_LONG_SIDE / max(h, w)
    interp = cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA
    return cv2.resize(img, None, fx=scale, fy=scale, interpolation=interp)


def _deskew(binary: np.ndarray) -> np.ndarray:
    """Rotate so text lines are horizontal (small angles only)."""
    coords = np.column_stack(np.where(binary < 128))
    if len(coords) < 50:
        return binary
    angle = cv2.minAreaRect(coords[:, ::-1].astype("float32"))[-1]
    if angle > 45:
        angle -= 90
    if abs(angle) < 0.5 or abs(angle) > 15:
        return binary
    h, w = binary.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(binary, m, (w, h), flags=cv2.INTER_CUBIC, borderValue=255)


def prepare(bgr: np.ndarray) -> PreparedImage:
    card = detect_card(bgr)
    img = _resize(card if card is not None else bgr)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    gray = cv2.fastNlMeansDenoising(gray, None, h=7, templateWindowSize=7, searchWindowSize=21)

    # Dark cards with light text: OCR expects dark text on a light background.
    if np.median(gray) < 110:
        gray = cv2.bitwise_not(gray)

    otsu = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
    adaptive = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 41, 15)
    return PreparedImage(
        variants={"gray": gray, "otsu": _deskew(otsu), "adaptive": _deskew(adaptive)},
        card_detected=card is not None,
        width=img.shape[1],
        height=img.shape[0],
    )
