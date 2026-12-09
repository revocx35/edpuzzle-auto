"""Handwriting rendering: turn submission text into a page image that looks like a photo of paper.

The agent sets `paper` on a submission when the homework is one a teacher expects written by hand. The text is
drawn with the owner's own handwriting font over generated paper, then pushed through the effects a phone photo
of a sheet has: uneven light, grain, a small tilt, softness and JPEG. Nothing here touches the solver.

The font is a TTF the owner generates from a filled glyph sheet and uploads once (Settings → Handwriting). No
font, no paper: the caller falls back to plain text.
"""
from __future__ import annotations

import io
import os
import random
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw, ImageFilter, ImageFont

DPI = 150
PAGE = (1240, 1754)          # A4 at 150 dpi
MARGIN_X = 105
MARGIN_TOP = 140
MARGIN_BOTTOM = 150
FONT_PX = 40
LINE_H = 68
INK = (26, 31, 58)
MAX_PAGES = 12
FALLBACK_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


class HandwritingError(RuntimeError):
    def __init__(self, message: str, code: str = "handwriting_error"):
        super().__init__(message)
        self.code = code


def font_dir() -> Path:
    return Path(os.environ.get("DB_PATH", "/data/rubikon.db")).parent / "fonts"


def font_path(cfg: dict | None = None) -> Path:
    given = str((cfg or {}).get("handwriting_font") or "").strip()
    return Path(given) if given else font_dir() / "handwriting.ttf"


def configured(cfg: dict | None = None) -> bool:
    return font_path(cfg).is_file()


def save_font(data: bytes, cfg: dict | None = None) -> Path:
    """Store an uploaded TTF/OTF after proving Pillow can open it."""
    if len(data) > 8 * 1024 * 1024:
        raise HandwritingError("The font is larger than 8 MB.", "too_big")
    try:
        ImageFont.truetype(io.BytesIO(data), 32)
    except Exception as exc:  # noqa: BLE001 - Pillow raises several types
        raise HandwritingError("That file is not a usable font (TTF or OTF).", "bad_font") from exc
    path = font_path(cfg)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return path


def remove_font(cfg: dict | None = None) -> None:
    for path in (font_path(cfg), Path(str(font_path(cfg)) + ".sha256")):
        try:
            path.unlink()
        except OSError:
            pass


def _usable_font() -> tuple[str, bool]:
    """The owner's font if there is one, else a plain fallback so paper mode still works."""
    path = font_path()
    if path.is_file():
        return str(path), True
    if Path(FALLBACK_FONT).is_file():
        return FALLBACK_FONT, False
    raise HandwritingError("No handwriting font and no fallback font on this image.", "no_font")


def _paper(rng: random.Random) -> Image.Image:
    base = Image.new("RGB", PAGE, (247, 245, 238))
    noise = Image.effect_noise(PAGE, 9).convert("L")
    base = Image.blend(base, Image.merge("RGB", (noise, noise, noise)), 0.06)
    draw = ImageDraw.Draw(base)
    for _ in range(90):
        x, y = rng.randrange(PAGE[0]), rng.randrange(PAGE[1])
        draw.point((x, y), fill=(236, 232, 222))
    return base


def _wrap(draw: ImageDraw.ImageDraw, font: ImageFont.FreeTypeFont, text: str, width: int) -> list[str]:
    lines: list[str] = []
    for raw in text.splitlines() or [""]:
        words = raw.split()
        if not words:
            lines.append("")
            continue
        line = ""
        for word in words:
            probe = f"{line} {word}".strip()
            if draw.textlength(probe, font=font) <= width:
                line = probe
                continue
            if line:
                lines.append(line)
            while draw.textlength(word, font=font) > width and len(word) > 1:
                cut = len(word)
                while cut > 1 and draw.textlength(word[:cut], font=font) > width:
                    cut -= 1
                lines.append(word[:cut])
                word = word[cut:]
            line = word
        if line:
            lines.append(line)
    return lines


def _write_page(page: Image.Image, lines: list[str], font: ImageFont.FreeTypeFont, rng: random.Random) -> list[str]:
    """Draw [lines] with per-word jitter; returns the lines that did not fit."""
    draw = ImageDraw.Draw(page)
    y = MARGIN_TOP
    for index, line in enumerate(lines):
        if y + LINE_H > PAGE[1] - MARGIN_BOTTOM:
            return lines[index:]
        if not line:
            y += LINE_H
            continue
        x = MARGIN_X + rng.uniform(-2, 2)
        for word in line.split():
            jitter = rng.uniform(-1.6, 1.6)
            ink = tuple(max(0, min(255, c + rng.randint(-9, 9))) for c in INK)
            patch = Image.new("RGBA", (int(draw.textlength(word + " ", font=font)) + 24, LINE_H + 20), (0, 0, 0, 0))
            ImageDraw.Draw(patch).text((10, 6), word, font=font, fill=(*ink, 232))
            rotated = patch.rotate(jitter, resample=Image.Resampling.BICUBIC, expand=True)
            page.paste(rotated, (int(x - 10), int(y - 4 - rng.uniform(0, 1.8))), rotated)
            x += draw.textlength(word + " ", font=font)
        y += LINE_H
    return []


def _photograph(page: Image.Image, rng: random.Random) -> Image.Image:
    """Light falloff, grain, a small rotation and softness — the camera, not the pen."""
    light = Image.new("L", PAGE, 255)
    ldraw = ImageDraw.Draw(light)
    ldraw.ellipse((-PAGE[0] * 0.25, -PAGE[1] * 0.2, PAGE[0] * 1.15, PAGE[1] * 0.9), fill=255)
    ldraw.ellipse((PAGE[0] * 0.05, PAGE[1] * 0.05, PAGE[0] * 0.95, PAGE[1] * 0.95), fill=232)
    page = Image.composite(page, Image.new("RGB", PAGE, (196, 192, 184)), light.point(lambda v: v))

    noise = Image.effect_noise(PAGE, 6).convert("L")
    page = Image.blend(page, Image.merge("RGB", (noise, noise, noise)), 0.045)
    page = page.rotate(rng.uniform(-0.9, 0.9), resample=Image.Resampling.BICUBIC, expand=False, fillcolor=(240, 238, 231))
    return page.filter(ImageFilter.GaussianBlur(0.45))


def _jpeg_round_trip(page: Image.Image, rng: random.Random) -> Image.Image:
    buf = io.BytesIO()
    page.save(buf, "JPEG", quality=rng.randint(62, 74), optimize=True)
    data = buf.getvalue()
    return Image.open(io.BytesIO(data)).convert("RGB")


def render_pdf(text: str, out_path: Path, seed: str = "", cfg: dict | None = None) -> int:
    """Render [text] as a handwritten, photographed page set; returns the page count."""
    body = (text or "").strip()
    if not body:
        raise HandwritingError("The submission is empty.", "empty")
    font_file, _own = _usable_font()
    rng = random.Random(seed or body[:64])
    font = ImageFont.truetype(font_file, FONT_PX)

    probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    pending = _wrap(probe, font, body[:40000], PAGE[0] - 2 * MARGIN_X)

    pages: list[Image.Image] = []
    while pending and len(pages) < MAX_PAGES:
        page = _paper(rng)
        pending = _write_page(page, pending, font, rng)
        pages.append(_photograph(page, rng))
    if not pages:
        raise HandwritingError("Nothing could be rendered.", "empty")

    pages = [_jpeg_round_trip(p, rng) for p in pages]
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    first, rest = pages[0], pages[1:]
    first.save(out_path, "PDF", resolution=DPI, save_all=True, append_images=rest)
    return len(pages)
