#!/usr/bin/env python3
"""Render exhaustive H75F specimens, glyph atlases, comparisons, and HTML index."""

from __future__ import annotations

import html
import json
import pathlib
import shutil
import struct
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont

from bdf_to_h75f import REQUIRED_CODEPOINTS

ROOT = pathlib.Path(__file__).resolve().parent.parent
PREVIEWS = ROOT / "previews"
COLORS = {
    "page": "#08110e",
    "panel": "#071a12",
    "border": "#244236",
    "text": "#d6e8df",
    "muted": "#91a99e",
    "pixel": "#b9ff91",
    "baseline": "#245b78",
}
SHORT_SAMPLE = "ABC 0123 | Привет | Қазақша: ӘҒҚҢӨҰҮҺІ"
SPECIMEN_LINES = (
    ("ASCII upper", "ABCDEFGHIJKLMNOPQRSTUVWXYZ"),
    ("ASCII lower", "abcdefghijklmnopqrstuvwxyz"),
    ("Digits", "0123456789"),
    ("Punctuation", "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"),
    ("Russian 1", "Съешь же ещё этих мягких"),
    ("Russian 2", "французских булок, да выпей чаю."),
    ("Kazakh 1", "Қазақша: Әә Ғғ Ққ Ңң"),
    ("Kazakh 2", "Өө Ұұ Үү Һһ Іі"),
    ("Ambiguity", "0OОӨ 1IlІі 5S 8BВ"),
)


@dataclass(frozen=True)
class Glyph:
    bitmap_offset: int
    width: int
    height: int
    x_advance: int
    x_offset: int
    y_offset: int


@dataclass(frozen=True)
class Preview:
    pixels: set[tuple[int, int]]
    width: int
    height: int
    baseline: int
    fallback_count: int


class H75Font:
    def __init__(self, path: pathlib.Path):
        self.path = path
        self.data = path.read_bytes()
        if self.data[:4] != b"H75F":
            raise ValueError(f"{path}: not H75F")
        (
            self.glyph_count,
            self.map_count,
            self.fallback,
            self.y_advance,
            self.dmd_height,
            _,
            self.maps_offset,
            self.glyphs_offset,
            self.bitmap_offset,
        ) = struct.unpack_from("<HHHhHHIII", self.data, 16)
        if self.fallback >= self.glyph_count:
            raise ValueError(f"{path}: invalid fallback")

    def lookup(self, codepoint: int) -> int | None:
        for index in range(self.map_count):
            offset = self.maps_offset + index * 16
            kind, _, count, first, base, _, payload = struct.unpack_from(
                "<BBHIHHI", self.data, offset
            )
            if kind == 1:
                if first <= codepoint < first + count:
                    return base + codepoint - first
            elif kind == 2:
                for item in range(count):
                    delta = struct.unpack_from("<H", self.data, payload + item * 2)[0]
                    if first + delta == codepoint:
                        return base + item
            elif kind == 3 and first <= codepoint < first + 256:
                relative = codepoint - first
                byte_index = relative >> 3
                mask = 1 << (relative & 7)
                bits = self.data[payload + byte_index]
                if bits & mask:
                    rank = sum(
                        self.data[payload + item].bit_count()
                        for item in range(byte_index)
                    )
                    rank += (bits & (mask - 1)).bit_count()
                    return base + rank
        return None

    def glyph(self, index: int) -> Glyph:
        bitmap, width, height, advance, x_offset, y_offset, _ = struct.unpack_from(
            "<HBBBbbB", self.data, self.glyphs_offset + index * 8
        )
        return Glyph(bitmap, width, height, advance, x_offset, y_offset)

    def render(self, text: str) -> Preview:
        placements: list[tuple[int, Glyph]] = []
        pen_x = 0
        min_x = 0
        max_x = 0
        min_y = -self.dmd_height
        max_y = 0
        fallback_count = 0
        for character in text:
            index = self.lookup(ord(character))
            if index is None:
                index = self.fallback
                fallback_count += 1
            glyph = self.glyph(index)
            placements.append((pen_x, glyph))
            min_x = min(min_x, pen_x + glyph.x_offset)
            max_x = max(max_x, pen_x + glyph.x_offset + glyph.width, pen_x + glyph.x_advance)
            min_y = min(min_y, glyph.y_offset)
            max_y = max(max_y, glyph.y_offset + glyph.height)
            pen_x += glyph.x_advance

        width = max(1, max_x - min_x) + 2
        height = max(1, max_y - min_y) + 2
        origin_x = 1 - min_x
        baseline = 1 - min_y
        pixels: set[tuple[int, int]] = set()
        for glyph_pen_x, glyph in placements:
            glyph_x = origin_x + glyph_pen_x + glyph.x_offset
            glyph_y = baseline + glyph.y_offset
            for y in range(glyph.height):
                for x in range(glyph.width):
                    source_bit = y * glyph.width + x
                    byte = self.data[
                        self.bitmap_offset + glyph.bitmap_offset + (source_bit >> 3)
                    ]
                    if byte & (0x80 >> (source_bit & 7)):
                        pixels.add((glyph_x + x, glyph_y + y))
        return Preview(pixels, width, height, baseline, fallback_count)


def ui_font(size: int) -> ImageFont.ImageFont:
    path = ROOT / "sources" / "dejavu-sans-mono" / "DejaVuSansMono.ttf"
    return ImageFont.truetype(path, size) if path.exists() else ImageFont.load_default()


def pixel_scale(dmd_height: int) -> int:
    if dmd_height <= 9:
        return 4
    if dmd_height <= 14:
        return 3
    if dmd_height <= 24:
        return 2
    return 1


def draw_h75(
    draw: ImageDraw.ImageDraw,
    preview: Preview,
    left: int,
    top: int,
    scale: int,
    border: bool = True,
) -> None:
    if border:
        draw.rectangle(
            (left - 3, top - 3, left + preview.width * scale + 2, top + preview.height * scale + 2),
            fill=COLORS["panel"],
            outline=COLORS["border"],
        )
    baseline_y = top + preview.baseline * scale
    draw.line(
        (left, baseline_y, left + preview.width * scale, baseline_y),
        fill=COLORS["baseline"],
    )
    for x, y in preview.pixels:
        draw.rectangle(
            (
                left + x * scale,
                top + y * scale,
                left + (x + 1) * scale - 1,
                top + (y + 1) * scale - 1,
            ),
            fill=COLORS["pixel"],
        )


def contact_sheet(
    title: str,
    rows: list[tuple[str, H75Font]],
    output: pathlib.Path,
    scale: int | None = None,
) -> None:
    rendered = [
        (label, font, font.render(SHORT_SAMPLE), scale or pixel_scale(font.dmd_height))
        for label, font in rows
    ]
    label_font = ui_font(12)
    label_width = max(220, int(max(label_font.getlength(label) for label, _ in rows)) + 24)
    padding = 12
    row_gap = 8
    title_height = 32
    row_heights = [max(28, preview.height * item_scale) + row_gap for _, _, preview, item_scale in rendered]
    width = label_width + max(preview.width * item_scale for _, _, preview, item_scale in rendered) + padding * 2
    height = title_height + sum(row_heights) + padding
    image = Image.new("RGB", (width, height), COLORS["page"])
    draw = ImageDraw.Draw(image)
    draw.text((padding, 7), title, fill=COLORS["text"], font=ui_font(14))
    y = title_height
    for (label, _, preview, item_scale), row_height in zip(rendered, row_heights):
        draw.text((padding, y + 4), label, fill=COLORS["muted"], font=label_font)
        draw_h75(draw, preview, label_width, y + 2, item_scale)
        y += row_height
    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output, optimize=True)


def specimen(font: H75Font, report: dict[str, object], output: pathlib.Path) -> None:
    scale = pixel_scale(font.dmd_height)
    rendered = [(label, font.render(text)) for label, text in SPECIMEN_LINES]
    label_width = 130
    padding = 14
    title_height = 50
    row_gap = 9
    row_heights = [max(26, preview.height * scale) + row_gap for _, preview in rendered]
    width = label_width + max(preview.width * scale for _, preview in rendered) + padding * 2
    height = title_height + sum(row_heights) + padding
    image = Image.new("RGB", (width, height), COLORS["page"])
    draw = ImageDraw.Draw(image)
    title = f"{report['family']} / {report['style']} / {report['logicalSize']}px"
    subtitle = f"{report['sourceKind']} · {report['bytes']} bytes · 179 glyphs · fallback 0"
    draw.text((padding, 6), title, fill=COLORS["text"], font=ui_font(15))
    draw.text((padding, 27), subtitle, fill=COLORS["muted"], font=ui_font(10))
    y = title_height
    for (label, preview), row_height in zip(rendered, row_heights):
        if preview.fallback_count:
            raise ValueError(f"{font.path}: fallback in specimen line {label}")
        draw.text((padding, y + 4), label, fill=COLORS["muted"], font=ui_font(10))
        draw_h75(draw, preview, label_width, y + 2, scale)
        y += row_height
    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output, optimize=True)


def glyph_atlas(font: H75Font, report: dict[str, object], output: pathlib.Path) -> None:
    scale = pixel_scale(font.dmd_height)
    glyphs = [(codepoint, font.render(chr(codepoint))) for codepoint in REQUIRED_CODEPOINTS]
    if any(preview.fallback_count for _, preview in glyphs):
        raise ValueError(f"{font.path}: fallback in glyph atlas")
    columns = 12
    rows = (len(glyphs) + columns - 1) // columns
    cell_width = max(88, max(preview.width * scale for _, preview in glyphs) + 14)
    cell_height = max(58, max(preview.height * scale for _, preview in glyphs) + 27)
    title_height = 42
    width = columns * cell_width + 1
    height = title_height + rows * cell_height + 1
    image = Image.new("RGB", (width, height), COLORS["page"])
    draw = ImageDraw.Draw(image)
    title = f"Complete glyph atlas · {report['family']} · {report['style']} · {report['logicalSize']}px"
    draw.text((10, 8), title, fill=COLORS["text"], font=ui_font(14))
    for index, (codepoint, preview) in enumerate(glyphs):
        column = index % columns
        row = index // columns
        left = column * cell_width
        top = title_height + row * cell_height
        draw.rectangle(
            (left, top, left + cell_width, top + cell_height),
            outline=COLORS["border"],
        )
        character = "SPACE" if codepoint == 0x20 else chr(codepoint)
        draw.text(
            (left + 5, top + 4),
            f"U+{codepoint:04X} {character}",
            fill=COLORS["muted"],
            font=ui_font(9),
        )
        preview_left = left + max(4, (cell_width - preview.width * scale) // 2)
        preview_top = top + 20
        draw_h75(draw, preview, preview_left, preview_top, scale, border=False)
    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output, optimize=True)


def html_index(manifest: dict[str, object], reports: list[dict[str, object]]) -> None:
    families: dict[str, list[dict[str, object]]] = {}
    for report in reports:
        families.setdefault(str(report["family"]), []).append(report)
    cards: list[str] = []
    for family, items in sorted(families.items()):
        item_cards: list[str] = []
        for report in sorted(items, key=lambda item: (str(item["style"]), int(item["logicalSize"]))):
            stem = pathlib.Path(str(report["output"])).stem
            label = f"{report['family']} {report['style']} {report['logicalSize']}px"
            search = html.escape(label.lower())
            item_cards.append(f"""
<article class="card" data-search="{search}">
  <h3>{html.escape(label)}</h3>
  <p>{report['sourceKind']} · {report['bytes']} bytes · CRC {report['crc32c']}</p>
  <a href="specimens/{stem}.png"><img loading="lazy" src="specimens/{stem}.png" alt="{html.escape(label)}"></a>
  <nav><a href="../{report['output']}">H75F</a><a href="glyph-atlas/{stem}.png">179 glyph atlas</a></nav>
</article>""")
        families_sheet = family.lower().replace(" ", "-")
        cards.append(f"""
<section class="family">
  <h2>{html.escape(family)}</h2>
  <p><a href="families/{families_sheet}.png">Family size sheet</a></p>
  <div class="grid">{''.join(item_cards)}</div>
</section>""")

    document = f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>H75F exhaustive previews</title>
<style>
:root {{ color-scheme: dark; font-family: system-ui,sans-serif; background:#08110e; color:#d6e8df; }}
body {{ margin:0 auto; max-width:1600px; padding:24px; }}
a {{ color:#9de7c2; }} h1,h2,h3 {{ margin:.3em 0; }} .hero {{ position:sticky; top:0; z-index:2; padding:16px; background:#0b1813ee; border:1px solid #244236; }}
input {{ width:min(700px,95%); padding:10px; color:inherit; background:#071a12; border:1px solid #365a4b; }}
.stats {{ color:#91a99e; }} .family {{ margin:34px 0; }} .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(340px,1fr)); gap:14px; }}
.card {{ min-width:0; padding:12px; background:#0b1813; border:1px solid #244236; }} .card p {{ color:#91a99e; font-size:12px; }}
.card img {{ width:100%; max-height:310px; object-fit:contain; object-position:left top; background:#071a12; border:1px solid #244236; }}
.card nav {{ display:flex; gap:16px; margin-top:8px; }} .hidden {{ display:none !important; }}
</style></head><body>
<header class="hero"><h1>H75F exhaustive previews</h1>
<p class="stats">{len(reports)} H75F · {len(manifest['catalogs'])} H75C · 179 glyphs each · ASCII + Russian + Kazakh</p>
<p><a href="overview.png">Overview</a> · <a href="micro-overview.png">Micro 6–9px</a> · <a href="README.md">Preview guide</a></p>
<input id="filter" type="search" placeholder="Filter: family, style, size (for example: Noto Bold 24)"></header>
{''.join(cards)}
<script>
const input=document.querySelector('#filter'); input.addEventListener('input',()=>{{const q=input.value.toLowerCase().trim(); document.querySelectorAll('.card').forEach(x=>x.classList.toggle('hidden',q&&!x.dataset.search.includes(q))); document.querySelectorAll('.family').forEach(x=>x.classList.toggle('hidden',![...x.querySelectorAll('.card')].some(c=>!c.classList.contains('hidden'))));}});
</script></body></html>"""
    (PREVIEWS / "index.html").write_text(document, encoding="utf-8")


def main() -> None:
    if PREVIEWS.exists():
        shutil.rmtree(PREVIEWS)
    PREVIEWS.mkdir()
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    reports: list[dict[str, object]] = manifest["fonts"]
    loaded: list[tuple[dict[str, object], H75Font]] = [
        (report, H75Font(ROOT / str(report["output"]))) for report in reports
    ]

    for report, font in loaded:
        stem = font.path.stem
        specimen(font, report, PREVIEWS / "specimens" / f"{stem}.png")
        glyph_atlas(font, report, PREVIEWS / "glyph-atlas" / f"{stem}.png")

    family_groups: dict[str, list[tuple[dict[str, object], H75Font]]] = {}
    for report, font in loaded:
        family_groups.setdefault(str(report["family"]), []).append((report, font))
    for family, items in sorted(family_groups.items()):
        rows = [
            (f"{report['style']} {report['logicalSize']}px", font)
            for report, font in sorted(items, key=lambda item: (str(item[0]["style"]), int(item[0]["logicalSize"])))
        ]
        name = family.lower().replace(" ", "-")
        contact_sheet(f"{family} · all generated H75F", rows, PREVIEWS / "families" / f"{name}.png")

    by_size: dict[int, list[tuple[dict[str, object], H75Font]]] = {}
    for report, font in loaded:
        by_size.setdefault(int(report["logicalSize"]), []).append((report, font))
    for size, items in sorted(by_size.items()):
        rows = [
            (f"{report['family']} {report['style']}", font)
            for report, font in sorted(items, key=lambda item: (str(item[0]["family"]), str(item[0]["style"])))
        ]
        contact_sheet(f"All H75F variants at logical size {size}px", rows, PREVIEWS / "comparisons" / f"size-{size}.png")

    preferred = []
    preferred_keys = {
        ("Terminus", "Bold", 16),
        ("Cozette", "Regular", 13),
        ("Gohufont", "Bold", 14),
        ("GNU Unifont", "Regular", 16),
        ("X11 Fixed", "9x15", 15),
        ("JetBrains Mono", "Regular", 16),
        ("Noto Sans Mono", "Regular", 16),
        ("Noto Sans Mono Condensed", "Regular", 16),
        ("DejaVu Sans Mono", "Regular", 16),
    }
    for report, font in loaded:
        key = (str(report["family"]), str(report["style"]), int(report["logicalSize"]))
        if key in preferred_keys:
            preferred.append((f"{key[0]} {key[1]} {key[2]}px", font))
    contact_sheet("H75F extended pack · representative overview", preferred, PREVIEWS / "overview.png")

    micro_preferred = []
    micro_keys = {
        ("JetBrains Mono", "Regular", 6),
        ("JetBrains Mono", "Regular", 7),
        ("JetBrains Mono", "Regular", 8),
        ("JetBrains Mono", "Regular", 9),
        ("Noto Sans Mono", "Regular", 7),
        ("Noto Sans Mono", "Regular", 8),
        ("Noto Sans Mono", "Regular", 9),
        ("Noto Sans Mono Condensed", "Regular", 8),
        ("Noto Sans Mono Condensed", "Regular", 9),
    }
    for report, font in loaded:
        key = (str(report["family"]), str(report["style"]), int(report["logicalSize"]))
        if key in micro_keys:
            micro_preferred.append((f"{key[0]} {key[1]} {key[2]}px", font))
    contact_sheet(
        "H75F micro range · readability-focused selection",
        micro_preferred,
        PREVIEWS / "micro-overview.png",
    )

    html_index(manifest, reports)
    guide = f"""# Исчерпывающие превью H75F

- `index.html` — фильтруемая галерея всех {len(reports)} H75F;
- `overview.png` — по одному рекомендуемому представителю семейства;
- `micro-overview.png` — отобранные варианты малого ряда 6–9 px;
- `specimens/` — многострочный specimen каждого H75F;
- `glyph-atlas/` — все 179 символов каждого H75F с Unicode-кодами;
- `families/` — полный размерный ряд каждого семейства;
- `comparisons/` — сравнение всех вариантов для каждого логического размера.

Синяя линия в растровых блоках обозначает baseline. Все изображения построены
не из исходных TTF/BDF, а из уже сгенерированных H75F тем же MSB-first
алгоритмом, который используется в превью сервисной утилиты.
"""
    (PREVIEWS / "README.md").write_text(guide, encoding="utf-8")
    print(json.dumps({
        "specimens": len(reports),
        "glyphAtlases": len(reports),
        "familySheets": len(family_groups),
        "sizeComparisons": len(by_size),
        "htmlIndex": "previews/index.html",
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
