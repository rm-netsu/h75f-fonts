#!/usr/bin/env python3
"""Convert a Unicode BDF bitmap font subset to dmd-pico H75F/H75C."""

from __future__ import annotations

import argparse
import gzip
import json
import pathlib
import struct
from dataclasses import dataclass
from typing import Iterable, TextIO

H75F_MAGIC = b"H75F"
H75F_VERSION = 1
H75F_HEADER_SIZE = 48
H75F_MAP_SIZE = 16
H75F_GLYPH_SIZE = 8
H75C_MAGIC = b"H75C"
H75C_HEADER_SIZE = 32
H75C_ENTRY_SIZE = 16
H75C_FONT_LIMIT = 8
H75C_CAPACITY = 0xBF00

ASCII = set(range(0x20, 0x7F))
RUSSIAN = set(range(0x0410, 0x0450)) | {0x0401, 0x0451}
KAZAKH = {
    0x0406, 0x0456,  # І і
    0x0492, 0x0493,  # Ғ ғ
    0x049A, 0x049B,  # Қ қ
    0x04A2, 0x04A3,  # Ң ң
    0x04AE, 0x04AF,  # Ү ү
    0x04B0, 0x04B1,  # Ұ ұ
    0x04BA, 0x04BB,  # Һ һ
    0x04D8, 0x04D9,  # Ә ә
    0x04E8, 0x04E9,  # Ө ө
}
REQUIRED_CODEPOINTS = sorted(ASCII | RUSSIAN | KAZAKH)


@dataclass(frozen=True)
class Glyph:
    width: int
    height: int
    x_advance: int
    x_offset: int
    y_offset: int
    bitmap: bytes


@dataclass(frozen=True)
class BdfFont:
    family: str
    y_advance: int
    dmd_height: int
    glyphs: dict[int, Glyph]


def crc32c(data: bytes, zero_offset: int | None = None, zero_length: int = 0) -> int:
    crc = 0xFFFFFFFF
    for index, byte in enumerate(data):
        value = 0 if zero_offset is not None and zero_offset <= index < zero_offset + zero_length else byte
        crc ^= value
        for _ in range(8):
            crc = (crc >> 1) ^ (0x82F63B78 if crc & 1 else 0)
    return (~crc) & 0xFFFFFFFF


def open_text(path: pathlib.Path) -> TextIO:
    if path.suffix.lower() == ".gz":
        return gzip.open(path, "rt", encoding="latin-1")
    return path.open("r", encoding="latin-1")


def quote_value(line: str) -> str:
    value = line.split(maxsplit=1)[1].strip()
    return value[1:-1] if value.startswith('"') and value.endswith('"') else value


def pack_bits(rows: list[str], width: int, height: int, scale: int) -> bytes:
    bits: list[int] = []
    if len(rows) != height:
        raise ValueError(f"BITMAP содержит {len(rows)} строк вместо {height}")
    for row in rows:
        row = row.strip()
        row_bits = len(row) * 4
        value = int(row or "0", 16)
        if row_bits < width:
            raise ValueError("Строка BITMAP короче BBX width")
        pixels = [(value >> (row_bits - 1 - x)) & 1 for x in range(width)]
        expanded = [pixel for pixel in pixels for _ in range(scale)]
        for _ in range(scale):
            bits.extend(expanded)
    result = bytearray((len(bits) + 7) // 8)
    for index, bit in enumerate(bits):
        if bit:
            result[index >> 3] |= 0x80 >> (index & 7)
    return bytes(result)


def pack_pixels(pixels: list[int]) -> bytes:
    result = bytearray((len(pixels) + 7) // 8)
    for index, bit in enumerate(pixels):
        if bit:
            result[index >> 3] |= 0x80 >> (index & 7)
    return bytes(result)


def parse_bdf(path: pathlib.Path, scale: int = 1) -> BdfFont:
    if scale < 1 or scale > 8:
        raise ValueError("scale должен быть в диапазоне 1..8")
    family = path.stem
    bounding_height = 0
    ascent = 0
    descent = 0
    glyphs: dict[int, Glyph] = {}
    current: dict[str, object] | None = None
    in_bitmap = False

    with open_text(path) as source:
        for raw_line in source:
            line = raw_line.strip()
            if current is None:
                if line.startswith("FAMILY_NAME "):
                    family = quote_value(line)
                elif line.startswith("FONTBOUNDINGBOX "):
                    bounding_height = int(line.split()[2])
                elif line.startswith("FONT_ASCENT "):
                    ascent = int(line.split()[1])
                elif line.startswith("FONT_DESCENT "):
                    descent = int(line.split()[1])
                elif line.startswith("STARTCHAR "):
                    current = {"encoding": -1, "dwidth": 0, "bbx": (0, 0, 0, 0), "rows": []}
                continue

            if in_bitmap:
                if line == "ENDCHAR":
                    encoding = int(current["encoding"])
                    if encoding >= 0:
                        width, height, x_offset, bottom_offset = current["bbx"]  # type: ignore[misc]
                        x_advance = int(current["dwidth"])
                        glyph = Glyph(
                            width=width * scale,
                            height=height * scale,
                            x_advance=x_advance * scale,
                            x_offset=x_offset * scale,
                            y_offset=-(bottom_offset + height) * scale,
                            bitmap=pack_bits(current["rows"], width, height, scale),  # type: ignore[arg-type]
                        )
                        if encoding in glyphs:
                            raise ValueError(f"Повторяющийся ENCODING U+{encoding:04X}")
                        glyphs[encoding] = glyph
                    current = None
                    in_bitmap = False
                else:
                    current["rows"].append(line)  # type: ignore[union-attr]
                continue

            if line.startswith("ENCODING "):
                values = [int(value) for value in line.split()[1:]]
                current["encoding"] = values[0] if values[0] >= 0 else (values[1] if len(values) > 1 else -1)
            elif line.startswith("DWIDTH "):
                current["dwidth"] = int(line.split()[1])
            elif line.startswith("BBX "):
                current["bbx"] = tuple(int(value) for value in line.split()[1:5])
            elif line == "BITMAP":
                in_bitmap = True
            elif line == "ENDCHAR":
                current = None

    dmd_height = (ascent + descent) or bounding_height
    if dmd_height <= 0:
        raise ValueError("В BDF отсутствуют корректные вертикальные метрики")
    return BdfFont(family, dmd_height * scale, dmd_height * scale, glyphs)


def ttf_codepoints(path: pathlib.Path) -> set[int]:
    from fontTools.ttLib import TTFont

    font = TTFont(path, lazy=True)
    try:
        return set().union(*(table.cmap.keys() for table in font["cmap"].tables if table.isUnicode()))
    finally:
        font.close()


def parse_ttf(path: pathlib.Path, dmd_height: int, threshold: int = 128) -> BdfFont:
    from fontTools.ttLib import TTFont
    from PIL import Image, ImageDraw, ImageFont

    if dmd_height < 6 or dmd_height > 127:
        raise ValueError("dmd_height должен быть в диапазоне 6..127")
    if threshold < 1 or threshold > 254:
        raise ValueError("threshold должен быть в диапазоне 1..254")
    available = ttf_codepoints(path)
    missing = [codepoint for codepoint in REQUIRED_CODEPOINTS if codepoint not in available]
    if missing:
        values = ", ".join(f"U+{codepoint:04X}" for codepoint in missing)
        raise ValueError(f"Шрифт не покрывает обязательный набор: {values}")

    source = TTFont(path, lazy=True)
    try:
        family = source["name"].getDebugName(1) or path.stem
    finally:
        source.close()

    selected_size = dmd_height
    selected = ImageFont.truetype(path, selected_size, layout_engine=ImageFont.Layout.BASIC)

    glyphs: dict[int, Glyph] = {}
    for codepoint in REQUIRED_CODEPOINTS:
        character = chr(codepoint)
        left, top, right, bottom = selected.getbbox(character, anchor="ls")
        advance = max(0, int(round(selected.getlength(character))))
        width = max(0, right - left)
        height = max(0, bottom - top)
        if width == 0 or height == 0:
            glyphs[codepoint] = Glyph(0, 0, advance, 0, 0, b"")
            continue
        image = Image.new("L", (width, height), 0)
        draw = ImageDraw.Draw(image)
        draw.text((-left, -top), character, font=selected, fill=255, anchor="ls")
        monochrome = image.point(lambda value: 255 if value >= threshold else 0)
        active = monochrome.getbbox()
        if active is None:
            glyphs[codepoint] = Glyph(0, 0, advance, 0, 0, b"")
            continue
        crop = monochrome.crop(active)
        crop_width, crop_height = crop.size
        pixels = [1 if value else 0 for value in crop.tobytes()]
        glyphs[codepoint] = Glyph(
            crop_width,
            crop_height,
            advance,
            left + active[0],
            top + active[1],
            pack_pixels(pixels),
        )

    result = BdfFont(f"{family} raster {selected_size}px", dmd_height, dmd_height, glyphs)
    return result


def choose_maps(codepoints: list[int]) -> list[dict[str, object]]:
    pages: dict[int, list[int]] = {}
    for codepoint in codepoints:
        pages.setdefault(codepoint & ~0xFF, []).append(codepoint)
    maps: list[dict[str, object]] = []
    glyph_base = 0
    for page in sorted(pages):
        values = sorted(pages[page])
        offsets = [value - page for value in values]
        contiguous = offsets == list(range(offsets[0], offsets[0] + len(offsets)))
        if contiguous:
            entry = {"kind": 1, "first": values[0], "payload": b""}
        elif len(values) * 2 <= 32:
            first = values[0]
            entry = {
                "kind": 2,
                "first": first,
                "payload": b"".join(struct.pack("<H", value - first) for value in values),
            }
        else:
            bitmap = bytearray(32)
            for offset in offsets:
                bitmap[offset >> 3] |= 1 << (offset & 7)
            entry = {"kind": 3, "first": page, "payload": bytes(bitmap)}
        entry.update(glyph_base=glyph_base, glyph_count=len(values), values=values)
        maps.append(entry)
        glyph_base += len(values)
    return maps


def require_metrics(glyph: Glyph, codepoint: int) -> None:
    if not (0 <= glyph.width <= 255 and 0 <= glyph.height <= 255 and 0 <= glyph.x_advance <= 255):
        raise ValueError(f"U+{codepoint:04X}: размер glyph не помещается в H75F")
    if not (-128 <= glyph.x_offset <= 127 and -128 <= glyph.y_offset <= 127):
        raise ValueError(f"U+{codepoint:04X}: offset glyph не помещается в H75F")


def build_h75f(font: BdfFont) -> tuple[bytes, dict[str, object]]:
    missing = [codepoint for codepoint in REQUIRED_CODEPOINTS if codepoint not in font.glyphs]
    if missing:
        values = ", ".join(f"U+{codepoint:04X}" for codepoint in missing)
        raise ValueError(f"Шрифт не покрывает обязательный набор: {values}")

    maps = choose_maps(REQUIRED_CODEPOINTS)
    ordered_codepoints = [codepoint for entry in maps for codepoint in entry["values"]]  # type: ignore[misc]
    bitmap = bytearray()
    glyph_records = bytearray()
    for codepoint in ordered_codepoints:
        glyph = font.glyphs[codepoint]
        require_metrics(glyph, codepoint)
        if len(bitmap) > 0xFFFF:
            raise ValueError("Bitmap offset превышает uint16")
        glyph_records += struct.pack(
            "<HBBBbbB",
            len(bitmap), glyph.width, glyph.height, glyph.x_advance,
            glyph.x_offset, glyph.y_offset, 0,
        )
        bitmap += glyph.bitmap
    if len(bitmap) > 0x10000:
        raise ValueError("Bitmap H75F превышает 64 КиБ")

    maps_offset = H75F_HEADER_SIZE
    glyphs_offset = maps_offset + len(maps) * H75F_MAP_SIZE
    bitmap_offset = glyphs_offset + len(glyph_records)
    payload_offset = bitmap_offset + len(bitmap)
    map_records = bytearray()
    payloads = bytearray()
    map_report: list[dict[str, object]] = []
    for entry in maps:
        payload = entry["payload"]  # type: ignore[assignment]
        absolute = payload_offset + len(payloads) if payload else 0
        map_records += struct.pack(
            "<BBHIHHI",
            entry["kind"], 0, entry["glyph_count"], entry["first"],
            entry["glyph_base"], len(payload), absolute,
        )
        payloads += payload
        map_report.append({
            "kind": entry["kind"],
            "first": f"U+{entry['first']:04X}",
            "glyphBase": entry["glyph_base"],
            "glyphCount": entry["glyph_count"],
            "payloadBytes": len(payload),
        })

    total_size = payload_offset + len(payloads)
    fallback = ordered_codepoints.index(ord("?"))
    header = bytearray(H75F_HEADER_SIZE)
    struct.pack_into(
        "<4sHHIIHHHhHHIIIII",
        header, 0,
        H75F_MAGIC, H75F_VERSION, H75F_HEADER_SIZE, total_size, 0,
        len(ordered_codepoints), len(maps), fallback, font.y_advance,
        font.dmd_height, 0, maps_offset, glyphs_offset, bitmap_offset,
        len(bitmap), 0,
    )
    blob = bytes(header + map_records + glyph_records + bitmap + payloads)
    crc = crc32c(blob, 44, 4)
    blob = blob[:44] + struct.pack("<I", crc) + blob[48:]
    return blob, {
        "family": font.family,
        "bytes": len(blob),
        "glyphs": len(ordered_codepoints),
        "dmdHeight": font.dmd_height,
        "yAdvance": font.y_advance,
        "bitmapBytes": len(bitmap),
        "fallbackGlyph": fallback,
        "crc32c": f"{crc:08x}",
        "maps": map_report,
    }


def validate_h75f(blob: bytes) -> tuple[int, int]:
    if len(blob) < H75F_HEADER_SIZE or blob[:4] != H75F_MAGIC:
        raise ValueError("Файл не является H75F")
    if struct.unpack_from("<H", blob, 4)[0] != H75F_VERSION:
        raise ValueError("Неподдерживаемая версия H75F")
    if struct.unpack_from("<I", blob, 8)[0] != len(blob):
        raise ValueError("Некорректный размер H75F")
    expected = struct.unpack_from("<I", blob, 44)[0]
    if crc32c(blob, 44, 4) != expected:
        raise ValueError("CRC32C H75F не совпадает")
    return struct.unpack_from("<H", blob, 24)[0], expected


def build_h75c(fonts: Iterable[tuple[int, bytes]]) -> tuple[bytes, dict[str, object]]:
    ordered = sorted(fonts, key=lambda item: item[0])
    sizes = [size for size, _ in ordered]
    if not ordered or len(ordered) > H75C_FONT_LIMIT:
        raise ValueError("H75C должен содержать 1..8 шрифтов")
    if len(set(sizes)) != len(sizes) or any(size < 1 or size > 255 for size in sizes):
        raise ValueError("Размеры H75C должны быть уникальными и входить в 1..255")

    entries_offset = H75C_HEADER_SIZE
    payload_offset = entries_offset + len(ordered) * H75C_ENTRY_SIZE
    entries = bytearray()
    payload = bytearray()
    report_fonts: list[dict[str, object]] = []
    for size, blob in ordered:
        dmd_height, crc = validate_h75f(blob)
        offset = payload_offset + len(payload)
        entries += struct.pack("<BBHIII", size, dmd_height, 0, offset, len(blob), crc32c(blob))
        payload += blob
        report_fonts.append({"size": size, "dmdHeight": dmd_height, "bytes": len(blob), "crc32c": f"{crc:08x}"})
    total_size = payload_offset + len(payload)
    if total_size > H75C_CAPACITY:
        raise ValueError(f"H75C занимает {total_size} байт при лимите {H75C_CAPACITY}")

    header = bytearray(H75C_HEADER_SIZE)
    struct.pack_into(
        "<4sHHIHHIIII", header, 0,
        H75C_MAGIC, 1, H75C_HEADER_SIZE, total_size,
        len(ordered), 0, entries_offset, payload_offset, 0, 0,
    )
    catalog = bytes(header + entries + payload)
    crc = crc32c(catalog, 24, 4)
    catalog = catalog[:24] + struct.pack("<I", crc) + catalog[28:]
    return catalog, {"bytes": len(catalog), "fontCount": len(ordered), "crc32c": f"{crc:08x}", "fonts": report_fonts}


def write_report(path: pathlib.Path | None, report: dict[str, object]) -> None:
    if path:
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def command_font(args: argparse.Namespace) -> None:
    if args.input.suffix.lower() in {".ttf", ".otf"}:
        if args.dmd_height is None:
            raise ValueError("Для TTF/OTF требуется --dmd-height")
        source = parse_ttf(args.input, args.dmd_height, args.threshold)
    else:
        source = parse_bdf(args.input, args.scale)
    blob, report = build_h75f(source)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(blob)
    report.update(source=str(args.input), output=str(args.output), scale=args.scale)
    write_report(args.report, report)
    print(json.dumps(report, ensure_ascii=False))


def command_catalog(args: argparse.Namespace) -> None:
    fonts: list[tuple[int, bytes]] = []
    for item in args.font:
        size_text, separator, path_text = item.partition("=")
        if not separator:
            raise ValueError(f"Ожидалось SIZE=PATH, получено: {item}")
        fonts.append((int(size_text), pathlib.Path(path_text).read_bytes()))
    blob, report = build_h75c(fonts)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(blob)
    report.update(output=str(args.output))
    write_report(args.report, report)
    print(json.dumps(report, ensure_ascii=False))


def command_coverage(args: argparse.Namespace) -> None:
    if args.input.suffix.lower() in {".ttf", ".otf"}:
        available = ttf_codepoints(args.input)
        family = args.input.stem
    else:
        font = parse_bdf(args.input)
        available = set(font.glyphs)
        family = font.family
    missing = [codepoint for codepoint in REQUIRED_CODEPOINTS if codepoint not in available]
    report = {
        "source": str(args.input),
        "family": family,
        "required": len(REQUIRED_CODEPOINTS),
        "present": len(REQUIRED_CODEPOINTS) - len(missing),
        "missing": [f"U+{codepoint:04X}" for codepoint in missing],
    }
    print(json.dumps(report, ensure_ascii=False))
    if missing:
        raise SystemExit(2)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)

    coverage = commands.add_parser("coverage", help="проверить обязательный набор")
    coverage.add_argument("input", type=pathlib.Path)
    coverage.set_defaults(handler=command_coverage)

    font = commands.add_parser("font", help="конвертировать BDF в H75F")
    font.add_argument("input", type=pathlib.Path)
    font.add_argument("output", type=pathlib.Path)
    font.add_argument("--scale", type=int, default=1)
    font.add_argument("--dmd-height", type=int)
    font.add_argument("--threshold", type=int, default=128)
    font.add_argument("--report", type=pathlib.Path)
    font.set_defaults(handler=command_font)

    catalog = commands.add_parser("catalog", help="собрать H75C из H75F")
    catalog.add_argument("output", type=pathlib.Path)
    catalog.add_argument("font", nargs="+", help="SIZE=PATH")
    catalog.add_argument("--report", type=pathlib.Path)
    catalog.set_defaults(handler=command_catalog)
    return root


def main() -> None:
    args = parser().parse_args()
    args.handler(args)


if __name__ == "__main__":
    main()
