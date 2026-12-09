#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Find a font that really covers the characters a figure needs.

Chinese labels are a common failure mode: matplotlib silently draws empty
boxes ("tofu") when the selected family has no CJK glyphs, and the warning is
easy to miss in a long build log. This tool checks glyph coverage instead of
trusting a family name, then prints the exact rcParams to use.

Standard library plus optional matplotlib/fontTools. When fontTools is
unavailable, coverage is reported as ``unverified`` instead of assumed.

Usage:
    python3 font_probe.py --text "酶活性 (μmol·min⁻¹)" --json
    python3 font_probe.py --text "时间" --family "SimHei" --json
    python3 font_probe.py --list-cjk
"""
from __future__ import annotations

import argparse
import json
import sys

# Families that usually carry CJK coverage, in rough order of preference for
# scientific figures (sans-serif first, then serif).
CJK_CANDIDATES = [
    "Noto Sans CJK SC", "Noto Sans CJK JP", "Source Han Sans SC", "Source Han Sans",
    "WenQuanYi Zen Hei", "WenQuanYi Micro Hei", "Noto Sans SC", "Noto Serif CJK SC",
    "Microsoft YaHei", "SimHei", "PingFang SC", "Heiti SC", "STHeiti",
    "Hiragino Sans GB", "DengXian", "Arial Unicode MS", "DejaVu Sans",
]


def load_font_manager():
    try:
        import logging
        from matplotlib import font_manager
        # findfont emits a warning per family when only odd weights exist; that
        # noise buries the actual result.
        logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
        return font_manager
    except Exception:
        return None


def font_path(family: str):
    fm = load_font_manager()
    if fm is None:
        return None
    try:
        return fm.findfont(fm.FontProperties(family=family), fallback_to_default=False)
    except Exception:
        return None


def coverage(path: str, text: str):
    """Return (status, missing_characters)."""
    try:
        from fontTools.ttLib import TTFont
    except Exception:
        return "unverified", []
    try:
        font = TTFont(path, fontNumber=0, lazy=True)
        cmap = set()
        for table in font["cmap"].tables:
            cmap.update(table.cmap.keys())
        missing = sorted({ch for ch in text if not ch.isspace() and ord(ch) not in cmap})
        return ("covered" if not missing else "missing_glyphs"), missing
    except Exception:
        return "unverified", []


def available_families():
    fm = load_font_manager()
    if fm is None:
        return []
    return sorted({f.name for f in fm.fontManager.ttflist})


def main() -> int:
    ap = argparse.ArgumentParser(description="Check CJK/unit glyph coverage and emit matplotlib rcParams.")
    ap.add_argument("--text", default="", help="Text that will appear on the figure")
    ap.add_argument("--family", default=None, help="Test one specific family instead of the candidate list")
    ap.add_argument("--list-cjk", action="store_true", help="List installed families that look CJK-capable")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    families = available_families()
    if args.list_cjk:
        looks_cjk = [f for f in families if any(k in f for k in
                    ("CJK", "Han", "Hei", "Song", "Kai", "Fang", "YaHei", "SimSun", "SimHei",
                     "Noto Sans SC", "WenQuanYi", "PingFang", "Yu Gothic", "Meiryo"))]
        payload = {"installed_family_count": len(families), "cjk_like_families": looks_cjk}
        print(json.dumps(payload, ensure_ascii=False, indent=2) if args.json else "\n".join(looks_cjk))
        return 0

    if not args.text:
        ap.error("--text is required unless --list-cjk is used")
    if not families:
        payload = {"status": "matplotlib_unavailable",
                   "note": "matplotlib is not importable here; install it or set fonts in the renderer directly."}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 2

    tested = [args.family] if args.family else [f for f in CJK_CANDIDATES if f in families] + families
    results, chosen = [], None
    seen, seen_files = set(), set()
    for family in tested:
        if family in seen:
            continue
        seen.add(family)
        path = font_path(family)
        if not path or path in seen_files:
            continue
        seen_files.add(path)
        status, missing = coverage(path, args.text)
        entry = {"family": family, "font_file": path, "coverage": status, "missing": missing}
        results.append(entry)
        if status == "covered":
            chosen = entry
            break
        if len(results) >= 40 and not args.family:
            break

    if chosen:
        rc = {
            "font.family": "sans-serif",
            "font.sans-serif": [chosen["family"], "DejaVu Sans"],
            "axes.unicode_minus": False,
            "svg.fonttype": "none",
            "pdf.fonttype": 42,
        }
        payload = {"status": "covered", "chosen": chosen, "rcparams": rc,
                   "tested": results[:8],
                   "note": "Apply rcParams before creating the figure; svg.fonttype=none keeps text editable."}
        code = 0
    else:
        # matplotlib >=3.6 falls back across the families listed in
        # font.sans-serif, so a chain can cover characters no single font has
        # (e.g. CJK from YaHei plus the superscript minus from DejaVu Sans).
        need = {ch for ch in args.text if not ch.isspace()}
        pool = sorted([e for e in results if e["coverage"] == "missing_glyphs"],
                      key=lambda e: len(e["missing"]))
        chain, covered = [], set()
        for entry in pool:
            if need <= covered:
                break
            gain = need - covered - set(entry["missing"])
            if gain:
                chain.append(entry["family"])
                covered |= gain
            if len(chain) >= 4:
                break
        chain_status = "covered_by_font_fallback_chain" if need <= covered else "missing"
        if chain and "DejaVu Sans" not in chain:
            chain.append("DejaVu Sans")
        payload = {"status": chain_status,
                   "font_chain": chain or None,
                   "still_missing": sorted(need - covered) if chain_status == "missing" else [],
                   "rcparams": {"font.family": "sans-serif", "font.sans-serif": chain,
                                "axes.unicode_minus": False, "svg.fonttype": "none", "pdf.fonttype": 42}
                   if chain else None,
                   "tested": results[:8],
                   "note": ("No single installed family covers every character. Install a CJK font, or record the "
                            "missing glyphs in exceptions and do not claim the labels render correctly.")}
        code = 0 if chain_status == "covered_by_font_fallback_chain" else 1
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(payload["status"], json.dumps(payload.get("chosen") or {}, ensure_ascii=False))
        if chosen:
            print(json.dumps(payload["rcparams"], ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
