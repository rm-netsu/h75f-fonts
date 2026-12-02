#!/usr/bin/env python3
"""Rebuild all H75F/H75C files and the integrity manifest in this pack."""

from __future__ import annotations

import hashlib
import json
import pathlib
import shutil
import sys
from collections import defaultdict

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from bdf_to_h75f import (  # noqa: E402
    H75C_CAPACITY,
    KAZAKH,
    REQUIRED_CODEPOINTS,
    RUSSIAN,
    build_h75c,
    build_h75f,
    parse_bdf,
    parse_ttf,
)

MICRO_SIZES = (6, 7, 8, 9)
OUTLINE_SIZES = MICRO_SIZES + (10, 12, 14, 16, 18, 20, 22, 24, 28, 32, 36, 40, 48, 56, 64)


def native_config(
    family_id: str,
    family: str,
    style: str,
    size: int,
    source: str,
    catalog: str,
    scale: int = 1,
) -> dict[str, object]:
    return {
        "familyId": family_id,
        "family": family,
        "style": style,
        "size": size,
        "source": source,
        "sourceKind": "BDF",
        "scale": scale,
        "catalog": catalog,
    }


def outline_configs(
    family_id: str,
    family: str,
    style: str,
    source: str,
    micro_thresholds: dict[int, int],
) -> list[dict[str, object]]:
    return [
        {
            "familyId": family_id,
            "family": family,
            "style": style,
            "size": size,
            "source": source,
            "sourceKind": "TTF",
            "threshold": micro_thresholds.get(size, 128),
            "catalog": f"{family_id}-{style.lower().replace(' ', '-')}",
        }
        for size in OUTLINE_SIZES
    ]


FONT_CONFIGS: list[dict[str, object]] = []

for size in (12, 14, 16, 18, 20, 22, 24, 28, 32):
    FONT_CONFIGS.append(native_config(
        "terminus", "Terminus", "Regular", size,
        f"sources/terminus/ter-u{size}n.bdf", "terminus-regular",
    ))
for size in (14, 16, 18, 20, 22, 24, 28, 32):
    FONT_CONFIGS.append(native_config(
        "terminus", "Terminus", "Bold", size,
        f"sources/terminus/ter-u{size}b.bdf", "terminus-bold",
    ))
for size in (14, 16):
    FONT_CONFIGS.append(native_config(
        "terminus", "Terminus", "VGA-Bold", size,
        f"sources/terminus/ter-u{size}v.bdf", "terminus-vga-bold",
    ))

for size, source, scale in (
    (13, "sources/cozette/cozette-13.bdf", 1),
    (26, "sources/cozette/cozette-26.bdf", 1),
    (39, "sources/cozette/cozette-13.bdf", 3),
    (52, "sources/cozette/cozette-13.bdf", 4),
):
    FONT_CONFIGS.append(native_config(
        "cozette", "Cozette", "Regular", size, source, "cozette-regular", scale,
    ))

for style, suffix in (("Regular", ""), ("Bold", "b")):
    for scale in (1, 2, 3, 4):
        FONT_CONFIGS.append(native_config(
            "gohufont", "Gohufont", style, 14 * scale,
            f"sources/gohufont/gohufont-uni-14{suffix}.bdf",
            f"gohufont-{style.lower()}", scale,
        ))

for scale in (1, 2, 3, 4):
    FONT_CONFIGS.append(native_config(
        "gnu-unifont", "GNU Unifont", "Regular", 16 * scale,
        "sources/unifont/unifont-16.0.04.bdf.gz", "gnu-unifont-regular", scale,
    ))

for filename, width, height, catalog in (
    ("6x12.bdf", 6, 12, "x11-fixed-main"),
    ("6x13.bdf", 6, 13, "x11-fixed-main"),
    ("7x13.bdf", 7, 13, "x11-fixed-7-wide"),
    ("8x13.bdf", 8, 13, "x11-fixed-8-wide"),
    ("7x14.bdf", 7, 14, "x11-fixed-main"),
    ("9x15.bdf", 9, 15, "x11-fixed-main"),
    ("9x18.bdf", 9, 18, "x11-fixed-main"),
    ("10x20.bdf", 10, 20, "x11-fixed-main"),
):
    FONT_CONFIGS.append(native_config(
        "x11-fixed", "X11 Fixed", f"{width}x{height}", height,
        f"sources/x11-fixed/{filename}", catalog,
    ))

FONT_CONFIGS += outline_configs(
    "jetbrains-mono", "JetBrains Mono", "Regular",
    "sources/jetbrains-mono/JetBrainsMono-Regular.ttf",
    {6: 96, 7: 64, 8: 64, 9: 80},
)
FONT_CONFIGS += outline_configs(
    "jetbrains-mono", "JetBrains Mono", "Bold",
    "sources/jetbrains-mono/JetBrainsMono-Bold.ttf",
    {6: 64, 7: 96, 8: 96, 9: 96},
)
FONT_CONFIGS += outline_configs(
    "noto-sans-mono", "Noto Sans Mono", "Regular",
    "sources/noto-sans-mono/NotoSansMono-Regular.ttf",
    {6: 64, 7: 80, 8: 80, 9: 64},
)
FONT_CONFIGS += outline_configs(
    "noto-sans-mono", "Noto Sans Mono", "Bold",
    "sources/noto-sans-mono/NotoSansMono-Bold.ttf",
    {6: 112, 7: 112, 8: 80, 9: 160},
)
FONT_CONFIGS += outline_configs(
    "noto-sans-mono-condensed", "Noto Sans Mono Condensed", "Regular",
    "sources/noto-sans-mono/NotoSansMono-Condensed-Regular.ttf",
    {6: 64, 7: 112, 8: 80, 9: 64},
)
FONT_CONFIGS += outline_configs(
    "noto-sans-mono-condensed", "Noto Sans Mono Condensed", "Bold",
    "sources/noto-sans-mono/NotoSansMono-Condensed-Bold.ttf",
    {6: 96, 7: 128, 8: 80, 9: 144},
)
FONT_CONFIGS += outline_configs(
    "dejavu-sans-mono", "DejaVu Sans Mono", "Regular",
    "sources/dejavu-sans-mono/DejaVuSansMono.ttf",
    {6: 64, 7: 80, 8: 80, 9: 80},
)
FONT_CONFIGS += outline_configs(
    "dejavu-sans-mono", "DejaVu Sans Mono", "Bold",
    "sources/dejavu-sans-mono/DejaVuSansMono-Bold.ttf",
    {6: 96, 7: 96, 8: 96, 9: 96},
)

SOURCES = [
    {
        "family": "Terminus",
        "version": "4.49.1",
        "url": "https://terminus-font.sourceforge.net/",
        "license": "SIL Open Font License 1.1",
        "licenseFile": "sources/terminus/LICENSE-OFL-1.1.txt",
    },
    {
        "family": "Cozette",
        "version": "1.30.0",
        "url": "https://github.com/the-moonwitch/Cozette/releases/tag/v.1.30.0",
        "license": "MIT",
        "licenseFile": "sources/cozette/LICENSE-MIT.txt",
    },
    {
        "family": "Gohufont",
        "version": "git cc36b8c9fed7141763e55dcee0a97abffcf08224",
        "url": "https://font.gohu.org/",
        "license": "WTFPL 2.0",
        "licenseFile": "sources/gohufont/LICENSE-WTFPL.txt",
    },
    {
        "family": "GNU Unifont",
        "version": "16.0.04",
        "url": "https://unifoundry.com/unifont.html",
        "license": "SIL Open Font License 1.1 / GPL with font exception",
        "licenseFile": "sources/unifont/LICENSE.txt",
    },
    {
        "family": "X11 Fixed Unicode",
        "version": "2008-04-21",
        "url": "https://www.cl.cam.ac.uk/~mgk25/ucs-fonts.html",
        "license": "Public domain",
        "licenseFile": "sources/x11-fixed/LICENSE-AND-README.txt",
    },
    {
        "family": "JetBrains Mono",
        "version": "2.305 / git 19371302b95d218af43299bce79ddbddd0bc364d",
        "url": "https://www.jetbrains.com/lp/mono/",
        "license": "SIL Open Font License 1.1",
        "licenseFile": "sources/jetbrains-mono/LICENSE-OFL-1.1.txt",
    },
    {
        "family": "Noto Sans Mono",
        "version": "Google Fonts a23c2cd328ea51097b6e32d8f9e0241261e2495e",
        "url": "https://fonts.google.com/noto/specimen/Noto+Sans+Mono",
        "license": "SIL Open Font License 1.1",
        "licenseFile": "sources/noto-sans-mono/LICENSE-OFL-1.1.txt",
    },
    {
        "family": "DejaVu Sans Mono",
        "version": "2.37",
        "url": "https://dejavu-fonts.github.io/",
        "license": "DejaVu / Bitstream Vera license",
        "licenseFile": "sources/dejavu-sans-mono/LICENSE.txt",
    },
]


def style_slug(value: str) -> str:
    return value.lower().replace(" ", "-")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_catalog_chunks(
    group: str,
    members: list[tuple[int, bytes]],
    output_directory: pathlib.Path,
) -> list[tuple[pathlib.Path, bytes, dict[str, object]]]:
    chunks: list[list[tuple[int, bytes]]] = []
    current: list[tuple[int, bytes]] = []
    for member in sorted(members, key=lambda item: item[0]):
        candidate = current + [member]
        try:
            build_h75c(candidate)
        except ValueError:
            if not current:
                raise
            chunks.append(current)
            current = [member]
            build_h75c(current)
        else:
            current = candidate
    if current:
        chunks.append(current)

    outputs: list[tuple[pathlib.Path, bytes, dict[str, object]]] = []
    for index, chunk in enumerate(chunks, start=1):
        blob, report = build_h75c(chunk)
        suffix = "" if len(chunks) == 1 else f"-part{index}"
        path = output_directory / f"{group}{suffix}.h75c"
        report.update({
            "group": group,
            "part": index,
            "partCount": len(chunks),
            "logicalSizes": [size for size, _ in chunk],
        })
        outputs.append((path, blob, report))
    return outputs


def main() -> None:
    fonts_directory = ROOT / "fonts"
    if fonts_directory.exists():
        shutil.rmtree(fonts_directory)
    h75f_directory = fonts_directory / "h75f"
    h75c_directory = fonts_directory / "h75c"
    h75f_directory.mkdir(parents=True)
    h75c_directory.mkdir(parents=True)

    font_reports: list[dict[str, object]] = []
    catalog_members: dict[str, list[tuple[int, bytes]]] = defaultdict(list)
    checksums: dict[str, str] = {}

    for config in FONT_CONFIGS:
        source_path = ROOT / str(config["source"])
        size = int(config["size"])
        if config["sourceKind"] == "TTF":
            source = parse_ttf(source_path, size, int(config.get("threshold", 128)))
        else:
            source = parse_bdf(source_path, int(config.get("scale", 1)))
        if source.dmd_height != size:
            raise ValueError(
                f"{source_path}: dmdHeight {source.dmd_height} не совпадает с logical size {size}"
            )
        blob, report = build_h75f(source)
        family_id = str(config["familyId"])
        style = str(config["style"])
        output_name = f"{family_id}-{size}-{style_slug(style)}.h75f"
        output_path = h75f_directory / output_name
        output_path.write_bytes(blob)
        relative_output = output_path.relative_to(ROOT).as_posix()
        report.update({
            "family": config["family"],
            "familyId": family_id,
            "style": style,
            "logicalSize": size,
            "source": source_path.relative_to(ROOT).as_posix(),
            "sourceKind": config["sourceKind"],
            "scale": int(config.get("scale", 1)),
            "threshold": config.get("threshold"),
            "output": relative_output,
            "sha256": digest(blob),
            "catalogGroup": config["catalog"],
        })
        font_reports.append(report)
        catalog_members[str(config["catalog"])].append((size, blob))
        checksums[relative_output] = digest(blob)

    catalog_reports: list[dict[str, object]] = []
    for group, members in sorted(catalog_members.items()):
        for output_path, blob, report in write_catalog_chunks(group, members, h75c_directory):
            output_path.write_bytes(blob)
            relative_output = output_path.relative_to(ROOT).as_posix()
            report.update({"output": relative_output, "sha256": digest(blob)})
            catalog_reports.append(report)
            checksums[relative_output] = digest(blob)

    manifest = {
        "name": "DMD Pico H75F Cyrillic + Kazakh Extended Font Pack",
        "h75fVersion": 1,
        "h75cVersion": 1,
        "characterSet": {
            "glyphCount": len(REQUIRED_CODEPOINTS),
            "ascii": "U+0020..U+007E",
            "russian": "А..я plus Ё/ё",
            "kazakh": "Әә Ғғ Ққ Ңң Өө Ұұ Үү Һһ Іі",
            "kazakhCodepoints": [f"U+{value:04X}" for value in sorted(KAZAKH)],
            "russianCodepointCount": len(RUSSIAN),
        },
        "rasterization": {
            "outlineMode": "FreeType grayscale raster; adaptive threshold 64..160 for 6..9px, threshold 128 for 10..64px; no antialiasing in H75F",
            "bitmapMode": "BDF pixels preserved exactly; scaled variants use nearest-neighbor integer scale",
        },
        "sources": SOURCES,
        "fonts": font_reports,
        "catalogs": catalog_reports,
    }
    manifest_path = ROOT / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    checksums["manifest.json"] = digest(manifest_path.read_bytes())
    checksum_path = ROOT / "SHA256SUMS"
    checksum_path.write_text(
        "".join(f"{value}  {path}\n" for path, value in sorted(checksums.items())),
        encoding="ascii",
    )
    print(json.dumps({
        "h75f": len(font_reports),
        "h75c": len(catalog_reports),
        "families": len({str(report["familyId"]) for report in font_reports}),
        "catalogGroups": len(catalog_members),
        "largestCatalogBytes": max(int(report["bytes"]) for report in catalog_reports),
        "capacityBytes": H75C_CAPACITY,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
