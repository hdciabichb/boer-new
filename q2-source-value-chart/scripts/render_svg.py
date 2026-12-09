#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Render SVG to PNG/PDF and independently inspect PNG output.

The renderer tries available local tools in order. Browser screenshots are a
PNG-only fallback and are not represented as PDF exports. PNG validation
checks file structure, dimensions, visible pixels, and optional pHYs DPI data.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import shutil
import struct
import subprocess
import tempfile
import sys
import zlib
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

PNG_SIG = b"\x89PNG\r\n\x1a\n"


def probe(name: str) -> bool:
    return shutil.which(name) is not None


def run_command(command, timeout=180) -> bool:
    try:
        subprocess.run(command, check=True, timeout=timeout,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        return True
    except Exception as exc:
        print("renderer command failed:", " ".join(map(str, command)), str(exc), file=sys.stderr)
        return False


def svg_dimension_to_css_px(value: str) -> Optional[float]:
    match = re.match(r"^\s*([0-9.]+)\s*(px|in|cm|mm|pt|pc)?\s*$", value or "", re.I)
    if not match:
        return None
    number = float(match.group(1))
    unit = (match.group(2) or "px").lower()
    factors = {"px": 1.0, "in": 96.0, "cm": 96.0 / 2.54, "mm": 96.0 / 25.4,
               "pt": 96.0 / 72.0, "pc": 16.0}
    return number * factors[unit]


def svg_css_size(svg: str) -> Tuple[int, int]:
    try:
        root = ET.parse(svg).getroot()
        width = svg_dimension_to_css_px(root.attrib.get("width", ""))
        height = svg_dimension_to_css_px(root.attrib.get("height", ""))
        if width and height:
            return max(1, round(width)), max(1, round(height))
        view_box = root.attrib.get("viewBox", "").replace(",", " ").split()
        if len(view_box) == 4:
            return max(1, round(float(view_box[2]))), max(1, round(float(view_box[3])))
    except Exception:
        pass
    return 1600, 1200


def png_chunk(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)


def set_png_dpi(path: str, dpi: int) -> None:
    """Write physical-resolution metadata after rasterization at the requested scale."""
    data = Path(path).read_bytes()
    if not data.startswith(PNG_SIG):
        raise ValueError("cannot add DPI metadata to a non-PNG file")
    out = bytearray(PNG_SIG)
    pos = 8
    inserted = False
    ppm = round(dpi / 0.0254)
    phys = png_chunk(b"pHYs", struct.pack(">IIB", ppm, ppm, 1))
    while pos + 12 <= len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        end = pos + 8 + length
        if end + 4 > len(data):
            raise ValueError("truncated PNG while adding DPI metadata")
        kind = data[pos + 4:pos + 8]
        chunk = data[pos:end + 4]
        if kind != b"pHYs":
            out.extend(chunk)
        if kind == b"IHDR" and not inserted:
            out.extend(phys)
            inserted = True
        pos = end + 4
        if kind == b"IEND":
            break
    if not inserted:
        raise ValueError("PNG has no IHDR chunk")
    Path(path).write_bytes(bytes(out))


def render_cairosvg(svg: str, output: str, dpi: int) -> bool:
    # cairocffi prints a paragraph of library-loading noise to stderr when the
    # cairo shared object is missing; capture it and report one short line.
    buffer = io.StringIO()
    try:
        with contextlib.redirect_stderr(buffer):
            import cairosvg
            if output.lower().endswith(".png"):
                css_width, css_height = svg_css_size(svg)
                output_width = max(1, round(css_width * dpi / 96.0))
                output_height = max(1, round(css_height * dpi / 96.0))
                cairosvg.svg2png(url=svg, write_to=output, dpi=dpi,
                                 output_width=output_width, output_height=output_height)
            else:
                cairosvg.svg2pdf(url=svg, write_to=output, dpi=dpi)
        return True
    except Exception:
        print("cairosvg unavailable (cairo shared library missing?); trying other renderers", file=sys.stderr)
        return False


def render_rsvg(svg: str, output: str, dpi: int) -> bool:
    if not probe("rsvg-convert"):
        return False
    fmt = "png" if output.lower().endswith(".png") else "pdf"
    return run_command(["rsvg-convert", "--format", fmt, "--dpi-x", str(dpi), "--dpi-y", str(dpi), "-o", output, svg])


def render_inkscape(svg: str, output: str, dpi: int) -> bool:
    if not probe("inkscape"):
        return False
    fmt = "png" if output.lower().endswith(".png") else "pdf"
    return run_command(["inkscape", svg, "--export-type=" + fmt, "--export-filename=" + output,
                        "--export-dpi=" + str(dpi)])


def svg_px_copy(svg: str) -> Optional[str]:
    """Write a temp copy whose root width/height are plain px.

    Several rasterizers (resvg in particular) reject physical units such as
    ``pt`` even though the SVG specification allows them. The copy only
    rewrites the two root attributes, so element ids, namespaces and
    ``xlink:href`` references stay byte-identical.
    """
    try:
        text = Path(svg).read_text(encoding="utf-8")
        match = re.search(r"<svg\b[^>]*>", text, re.S)
        if not match:
            return None
        tag = match.group(0)
        width_attr = re.search(r'\swidth\s*=\s*"([^"]*)"', tag)
        height_attr = re.search(r'\sheight\s*=\s*"([^"]*)"', tag)
        if not width_attr or not height_attr:
            return None
        width = svg_dimension_to_css_px(width_attr.group(1))
        height = svg_dimension_to_css_px(height_attr.group(1))
        if not width or not height:
            return None
        if re.fullmatch(r"\s*[0-9.]+\s*", width_attr.group(1)) and re.fullmatch(r"\s*[0-9.]+\s*", height_attr.group(1)):
            return svg  # already unitless pixels
        new_tag = re.sub(r'\swidth\s*=\s*"[^"]*"', ' width="%d"' % round(width), tag, count=1)
        new_tag = re.sub(r'\sheight\s*=\s*"[^"]*"', ' height="%d"' % round(height), new_tag, count=1)
        tmp = os.path.join(tempfile.mkdtemp(prefix="svgpx_"), os.path.basename(svg))
        Path(tmp).write_text(text[:match.start()] + new_tag + text[match.end():], encoding="utf-8")
        return tmp
    except Exception:
        return None


def render_resvg_py(svg: str, output: str, dpi: int) -> bool:
    """Pure-wheel Rust renderer (PNG only); works without system cairo."""
    if not output.lower().endswith(".png"):
        return False
    try:
        import resvg_py
    except Exception:
        return False
    source = svg_px_copy(svg) or svg
    try:
        css_width, css_height = svg_css_size(svg)
        data = resvg_py.svg_to_bytes(svg_path=source,
                                     width=max(1, round(css_width * dpi / 96.0)),
                                     height=max(1, round(css_height * dpi / 96.0)))
        if not data or not bytes(data).startswith(PNG_SIG):
            return False
        Path(output).write_bytes(bytes(data))
        return True
    except Exception as exc:
        print("resvg-py unavailable or failed:", str(exc), file=sys.stderr)
        return False


def render_resvg_cli(svg: str, output: str, dpi: int) -> bool:
    """resvg CLI renders PNG only; zoom is expressed as a scale factor."""
    if not probe("resvg") or not output.lower().endswith(".png"):
        return False
    return run_command(["resvg", "--zoom", str(dpi / 96.0), svg_px_copy(svg) or svg, output])


def render_imagemagick(svg: str, output: str, dpi: int) -> bool:
    tool = "magick" if probe("magick") else ("convert" if probe("convert") else None)
    if not tool:
        return False
    fmt = "png" if output.lower().endswith(".png") else "pdf"
    command = [tool] if tool == "magick" else []
    return run_command(command + ["-density", str(dpi), svg, output])


def render_svglib_pdf(svg: str, output: str, dpi: int) -> bool:
    """Pure-Python SVG->PDF path (svglib + reportlab); no PNG support."""
    if not output.lower().endswith(".pdf"):
        return False
    try:
        from svglib.svglib import svg2rlg
        from reportlab.graphics import renderPDF
    except Exception:
        return False
    try:
        drawing = svg2rlg(svg)
        if drawing is None:
            return False
        renderPDF.drawToFile(drawing, output)
        return True
    except Exception as exc:
        print("svglib/reportlab unavailable or failed:", str(exc), file=sys.stderr)
        return False


def browser_candidates() -> list:
    names = ["chromium", "chromium-browser", "google-chrome", "chrome", "google-chrome-stable",
             "msedge", "microsoft-edge", "microsoft-edge-stable"]
    found = [b for b in names if probe(b)]
    for path in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                 r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
                 r"C:\Program Files\Google\Chrome\Application\chrome.exe"):
        if os.path.isfile(path):
            found.append(path)
    return found


def render_browser_png(svg: str, output: str, dpi: int) -> bool:
    browser = next(iter(browser_candidates()), None)
    if not browser:
        return False
    svg_abs = Path(svg).resolve().as_uri()
    output_abs = str(Path(output).resolve())
    width, height = svg_css_size(svg)
    scale = dpi / 96.0
    return run_command([browser, "--headless", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
                        "--screenshot=" + output_abs, "--window-size=" + str(width) + "," + str(height),
                        "--force-device-scale-factor=" + str(scale), svg_abs], timeout=120)


def render_one(svg: str, output: str, dpi: int) -> Tuple[bool, str]:
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    renderers = [("cairosvg", render_cairosvg), ("resvg-py", render_resvg_py), ("resvg", render_resvg_cli),
                 ("rsvg-convert", render_rsvg), ("inkscape", render_inkscape)]
    if output.lower().endswith(".png"):
        renderers += [("imagemagick", render_imagemagick), ("browser-screenshot", render_browser_png)]
    else:
        renderers += [("svglib-reportlab", render_svglib_pdf), ("imagemagick", render_imagemagick)]
    attempted = []
    for name, fn in renderers:
        attempted.append(name)
        if fn(svg, output, dpi) and valid_output(output):
            if output.lower().endswith(".png"):
                try:
                    set_png_dpi(output, dpi)
                except Exception as exc:
                    print("could not write PNG DPI metadata:", str(exc), file=sys.stderr)
                    return False, name
            return True, name
        if os.path.isfile(output) and not valid_output(output):
            try:
                os.remove(output)
            except OSError:
                pass
    print("no renderer produced a valid file; tried: " + ", ".join(attempted), file=sys.stderr)
    return False, "none"


def valid_output(path: str) -> bool:
    try:
        if not os.path.isfile(path) or os.path.getsize(path) < 100:
            return False
        with open(path, "rb") as f:
            head = f.read(8)
        if path.lower().endswith(".png"):
            return head == PNG_SIG
        if path.lower().endswith(".pdf"):
            return head.startswith(b"%PDF-")
        return False
    except OSError:
        return False


def paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def parse_png(path: str) -> Tuple[dict, bytes, bytes, Optional[bytes]]:
    data = Path(path).read_bytes()
    if not data.startswith(PNG_SIG):
        raise ValueError("invalid PNG signature")
    pos = 8
    saw_iend = False
    meta: Dict[str, Any] = {"width": None, "height": None, "bit_depth": None, "color_type": None,
                            "interlace": None, "dpi_x": None, "dpi_y": None}
    idat = bytearray()
    palette = b""
    transparency = None
    while pos + 12 <= len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        chunk_type = data[pos + 4:pos + 8]
        end = pos + 8 + length
        if end + 4 > len(data):
            raise ValueError("truncated PNG chunk")
        chunk = data[pos + 8:end]
        recorded_crc = struct.unpack(">I", data[end:end + 4])[0]
        calculated_crc = zlib.crc32(chunk_type + chunk) & 0xFFFFFFFF
        if recorded_crc != calculated_crc:
            raise ValueError("PNG chunk CRC mismatch: " + chunk_type.decode("ascii", "replace"))
        if chunk_type == b"IHDR":
            if length != 13:
                raise ValueError("invalid IHDR")
            w, h, depth, ctype, comp, filt, interlace = struct.unpack(">IIBBBBB", chunk)
            meta.update(width=w, height=h, bit_depth=depth, color_type=ctype, interlace=interlace)
        elif chunk_type == b"IDAT":
            idat.extend(chunk)
        elif chunk_type == b"PLTE":
            palette = chunk
        elif chunk_type == b"tRNS":
            transparency = chunk
        elif chunk_type == b"pHYs" and length == 9:
            xppm, yppm, unit = struct.unpack(">IIB", chunk)
            if unit == 1:
                meta["dpi_x"] = xppm * 0.0254
                meta["dpi_y"] = yppm * 0.0254
        elif chunk_type == b"IEND":
            saw_iend = True
            break
        pos = end + 4
    if not meta["width"] or not meta["height"] or not idat or not saw_iend:
        raise ValueError("PNG is missing IHDR, IDAT or IEND")
    return meta, zlib.decompress(bytes(idat)), palette, transparency


def decode_png_samples(path: str, sample_limit: int = 200) -> Dict[str, Any]:
    meta, raw, palette, transparency = parse_png(path)
    w, h = int(meta["width"]), int(meta["height"])
    depth, ctype, interlace = meta["bit_depth"], meta["color_type"], meta["interlace"]
    if depth != 8 or interlace != 0 or ctype not in (0, 2, 3, 4, 6):
        # Optional Pillow fallback for uncommon but valid PNG encodings.
        try:
            from PIL import Image
            im = Image.open(path).convert("RGBA")
            w, h = im.size
            px = im.load()
            xs = sorted(set(min(w - 1, int(i * w / sample_limit)) for i in range(sample_limit)))
            ys = sorted(set(min(h - 1, int(i * h / sample_limit)) for i in range(sample_limit)))
            nonbg = sampled = 0
            for y in ys:
                for x in xs:
                    r, g, b, a = px[x, y]
                    sampled += 1
                    if a < 8:
                        continue
                    comp = [int(c * a / 255 + 255 * (1 - a / 255)) for c in (r, g, b)]
                    if not all(c >= 250 for c in comp):
                        nonbg += 1
            return {"width": w, "height": h, "sampled": sampled,
                    "nonbg_ratio": round(nonbg / max(1, sampled), 4),
                    "dpi_x": meta.get("dpi_x"), "dpi_y": meta.get("dpi_y"),
                    "decoder": "Pillow"}
        except Exception as exc:
            raise ValueError("unsupported PNG encoding and Pillow fallback unavailable: " + str(exc))

    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    stride = w * channels
    expected = h * (stride + 1)
    if len(raw) < expected:
        raise ValueError("decompressed PNG pixel data is truncated")
    previous = bytearray(stride)
    nonbg = sampled = 0
    step_x, step_y = max(1, w // sample_limit), max(1, h // sample_limit)
    yset = set(range(0, h, step_y))
    xset = set(range(0, w, step_x))
    offset = 0
    for y in range(h):
        filt = raw[offset]
        scan = bytearray(raw[offset + 1:offset + 1 + stride])
        offset += stride + 1
        if filt == 1:
            for i in range(stride):
                left = scan[i - channels] if i >= channels else 0
                scan[i] = (scan[i] + left) & 255
        elif filt == 2:
            for i in range(stride):
                scan[i] = (scan[i] + previous[i]) & 255
        elif filt == 3:
            for i in range(stride):
                left = scan[i - channels] if i >= channels else 0
                scan[i] = (scan[i] + ((left + previous[i]) // 2)) & 255
        elif filt == 4:
            for i in range(stride):
                left = scan[i - channels] if i >= channels else 0
                up = previous[i]
                upper_left = previous[i - channels] if i >= channels else 0
                scan[i] = (scan[i] + paeth(left, up, upper_left)) & 255
        elif filt != 0:
            raise ValueError("unsupported PNG filter type: " + str(filt))

        if y in yset:
            for x in xset:
                i = x * channels
                if ctype == 0:
                    r = g = b = scan[i]
                    a = 255
                elif ctype == 2:
                    r, g, b = scan[i:i + 3]
                    a = 255
                elif ctype == 3:
                    idx = scan[i]
                    if idx * 3 + 2 >= len(palette):
                        continue
                    r, g, b = palette[idx * 3:idx * 3 + 3]
                    a = transparency[idx] if transparency and idx < len(transparency) else 255
                elif ctype == 4:
                    r = g = b = scan[i]
                    a = scan[i + 1]
                else:
                    r, g, b, a = scan[i:i + 4]
                sampled += 1
                if a < 8:
                    continue
                comp = [int(c * a / 255 + 255 * (1 - a / 255)) for c in (r, g, b)]
                if not all(c >= 250 for c in comp):
                    nonbg += 1
        previous = scan
    return {"width": w, "height": h, "sampled": sampled,
            "nonbg_ratio": round(nonbg / max(1, sampled), 4),
            "dpi_x": meta.get("dpi_x"), "dpi_y": meta.get("dpi_y"), "decoder": "stdlib"}


def check_png(path: str, min_width: int, min_height: int, expected_dpi: Optional[float], tolerance: float,
              min_nonbg: float) -> Dict[str, Any]:
    if not os.path.isfile(path):
        return {"ok": False, "error": "file_not_found", "path": path}
    try:
        stats = decode_png_samples(path)
    except Exception as exc:
        return {"ok": False, "error": "png_decode_failed", "detail": str(exc), "path": path}
    failures = []
    if stats["width"] < min_width:
        failures.append("width_below_minimum")
    if stats["height"] < min_height:
        failures.append("height_below_minimum")
    if stats["nonbg_ratio"] <= min_nonbg:
        failures.append("image_blank_or_nearly_blank")
    if expected_dpi is not None:
        dx, dy = stats.get("dpi_x"), stats.get("dpi_y")
        if dx is None or dy is None:
            failures.append("dpi_metadata_missing")
        elif abs(dx - expected_dpi) > expected_dpi * tolerance or abs(dy - expected_dpi) > expected_dpi * tolerance:
            failures.append("dpi_mismatch")
    return {"ok": not failures, "failures": failures, **stats}


def check_pdf(path: str, expect_text=None, min_nonbg: float = 0.001) -> Dict[str, Any]:
    """Structural check of a PDF, plus text and ink checks when PyMuPDF exists.

    A PDF that merely exists is not evidence that it opens or carries the
    labels. When PyMuPDF is unavailable the report says ``structural_only``
    instead of pretending the content was verified.
    """
    if not os.path.isfile(path):
        return {"ok": False, "error": "file_not_found", "path": path}
    data = Path(path).read_bytes()
    failures = []
    if not data.startswith(b"%PDF-"):
        return {"ok": False, "error": "not_a_pdf", "path": path}
    if b"%%EOF" not in data[-4096:]:
        failures.append("missing_eof_marker")
    page_objects = len(re.findall(rb"/Type\s*/Page[^s]", data))
    if page_objects == 0:
        failures.append("no_page_objects")
    report: Dict[str, Any] = {"path": path, "bytes": len(data), "page_objects": page_objects,
                              "decoder": "structural", "failures": failures}
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(path)
        text = "".join(page.get_text() for page in doc)
        ink = 0.0
        if doc.page_count:
            pix = doc[0].get_pixmap(dpi=72)
            samples = pix.samples
            step = max(1, len(samples) // 40000)
            values = samples[::step]
            if values:
                ink = round(sum(1 for v in values if v < 250) / len(values), 4)
        report.update({"decoder": "pymupdf", "pages": doc.page_count,
                       "page_size_pt": [round(doc[0].rect.width, 1), round(doc[0].rect.height, 1)] if doc.page_count else None,
                       "text_characters": len(text.strip()), "ink_ratio": ink,
                       "fonts": [f[3] for f in doc[0].get_fonts()] if doc.page_count else []})
        if doc.page_count and len(text.strip()) == 0 and ink <= min_nonbg:
            failures.append("page_blank")
        missing = [t for t in (expect_text or []) if t not in text]
        if missing:
            failures.append("expected_text_missing")
            report["missing_expected_text"] = missing
        doc.close()
    except Exception as exc:
        report["note"] = "content not verified (PyMuPDF unavailable): " + str(exc)
    report["ok"] = not failures
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="Render SVG and verify real PNG output.")
    ap.add_argument("input", help="SVG to render, or PNG when --check is used")
    ap.add_argument("--outdir", default=".")
    ap.add_argument("--png", action="store_true")
    ap.add_argument("--pdf", action="store_true")
    ap.add_argument("--dpi", type=int, default=None, help="Target DPI (default 300 for rendering; omitted for --check skips DPI validation)")
    ap.add_argument("--check", action="store_true", help="Validate the supplied PNG")
    ap.add_argument("--min-width", type=int, default=0)
    ap.add_argument("--min-height", type=int, default=0)
    ap.add_argument("--dpi-tolerance", type=float, default=0.05)
    ap.add_argument("--min-nonbg-ratio", type=float, default=0.001)
    ap.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    ap.add_argument("--expect-text", action="append", default=[], metavar="TEXT",
                    help="Text that must appear in the PDF text layer (repeatable, --check on a PDF)")
    args = ap.parse_args()

    if args.check:
        if args.input.lower().endswith(".pdf"):
            report = check_pdf(args.input, args.expect_text, args.min_nonbg_ratio)
            print(json.dumps(report, ensure_ascii=False, indent=2) if args.json
                  else ("CHECK OK " if report.get("ok") else "CHECK FAIL ") + json.dumps(report, ensure_ascii=False))
            return 0 if report.get("ok") else 1
        if args.dpi is not None and args.dpi <= 0:
            ap.error("--dpi must be a positive integer")
        if args.dpi_tolerance < 0 or not 0 <= args.min_nonbg_ratio <= 1:
            ap.error("--dpi-tolerance must be non-negative and --min-nonbg-ratio must be between 0 and 1")
        report = check_png(args.input, args.min_width, args.min_height,
                           float(args.dpi) if args.dpi is not None else None,
                           args.dpi_tolerance, args.min_nonbg_ratio)
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(("CHECK OK " if report.get("ok") else "CHECK FAIL ") + json.dumps(report, ensure_ascii=False))
        return 0 if report.get("ok") else 1

    if not args.png and not args.pdf:
        ap.error("request at least one of --png or --pdf")
    dpi = args.dpi if args.dpi is not None else 300
    if dpi <= 0:
        ap.error("--dpi must be a positive integer")
    if not os.path.isfile(args.input):
        print("SVG input not found:", args.input, file=sys.stderr)
        return 2
    os.makedirs(args.outdir, exist_ok=True)
    base = os.path.splitext(os.path.basename(args.input))[0]
    results = {}
    failed = False
    for ext, requested in (("png", args.png), ("pdf", args.pdf)):
        if not requested:
            continue
        output = os.path.join(args.outdir, base + "." + ext)
        ok, renderer = render_one(args.input, output, dpi)
        item = {"ok": ok, "path": output if ok else None, "renderer": renderer}
        if ok and ext == "png":
            item["check"] = check_png(output, 0, 0, None, args.dpi_tolerance, args.min_nonbg_ratio)
            if not item["check"].get("ok"):
                item["ok"] = False
        results[ext] = item
        failed = failed or not item["ok"]
    report = {"ok": not failed, "requested_dpi": dpi, "exports": results}
    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else json.dumps(report, ensure_ascii=False))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
