#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validate source-to-chart traceability and declared chart checks.

Standard-library only. It validates source-cell references, numeric values,
SVG element IDs/styles, legend semantics, axis ranges and sampling coverage.
It does not infer statistical validity or judge visual quality.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import sys
import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

CELL_RE = re.compile(r"(?P<file>[^\s]+)\s+row\s*=\s*(?P<row>\d+)\s+col\s*=\s*([^\s]+)", re.I)
HEX_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")


def as_decimal(value: Any) -> Optional[Decimal]:
    if value is None or isinstance(value, bool):
        return None
    try:
        d = Decimal(str(value).strip().replace(",", ""))
        return d if d.is_finite() else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def close_num(a: Any, b: Any, rel_tol: Decimal = Decimal("1e-9"), abs_tol: Decimal = Decimal("1e-9")) -> bool:
    da, db = as_decimal(a), as_decimal(b)
    if da is None or db is None:
        return False
    return abs(da - db) <= max(abs_tol, rel_tol * max(abs(da), abs(db)))


def load_json(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        value = json.load(f)
    if not isinstance(value, dict):
        raise ValueError("result JSON root must be an object")
    return value


def flatten_content_map(value: Any) -> Tuple[List[dict], List[dict]]:
    series: List[dict] = []
    values: List[dict] = []
    if isinstance(value, dict):
        for item in value.get("series", []) if isinstance(value.get("series", []), list) else []:
            if isinstance(item, dict):
                series.append(item)
        for item in value.get("values", []) if isinstance(value.get("values", []), list) else []:
            if isinstance(item, dict):
                values.append(item)
    elif isinstance(value, list):
        for item in value:
            if not isinstance(item, dict):
                continue
            level = str(item.get("level", "")).lower()
            if level == "series":
                series.append(item)
            elif level == "value":
                values.append(item)
            elif "source_cell" in item or "source" in item:
                values.append(item)
            elif "data_col" in item:
                series.append(item)
    return series, values


def resolve_path(file_name: str, source_root: Optional[str], result_dir: str) -> Optional[Path]:
    candidate = Path(file_name)
    tries = [candidate] if candidate.is_absolute() else []
    if source_root:
        tries.append(Path(source_root) / candidate)
    tries.append(Path(result_dir) / candidate)
    tries.append(Path.cwd() / candidate)
    for p in tries:
        try:
            if p.is_file():
                return p.resolve()
        except OSError:
            pass
    return None


def read_delimited(path: Path) -> Tuple[List[str], List[List[str]]]:
    suffix = path.suffix.lower()
    if suffix not in (".csv", ".tsv", ".txt"):
        raise ValueError("unsupported tabular format for independent validation: " + suffix)
    delimiter = "\t" if suffix == ".tsv" else ","
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f, delimiter=delimiter))
    if not rows:
        raise ValueError("source table is empty")
    header = [str(x).strip() for x in rows[0]]
    return header, rows[1:]


def embedded_table(result: dict) -> Optional[Tuple[List[str], List[List[Any]]]]:
    table = result.get("source_table")
    if not isinstance(table, dict):
        return None
    header, rows = table.get("header"), table.get("rows")
    if isinstance(header, list) and isinstance(rows, list):
        return [str(x) for x in header], [list(r) for r in rows if isinstance(r, (list, tuple))]
    return None


def source_cell_for(item: dict) -> Optional[dict]:
    cell = item.get("source_cell")
    if isinstance(cell, dict):
        return cell
    source = item.get("source")
    if isinstance(source, str):
        match = CELL_RE.search(source)
        if match:
            # Legacy format: "file.csv row=2 col=value". Row is a physical
            # one-based line number, including the header row.
            col_match = re.search(r"\bcol\s*=\s*([^\s]+)", source, re.I)
            return {"file": match.group("file"), "row": int(match.group("row")),
                    "column": col_match.group(1) if col_match else None}
    return None


def get_cell(header: List[str], rows: List[List[Any]], row_number: Any, column: Any) -> Tuple[Optional[Any], Optional[str]]:
    try:
        row_num = int(row_number)
    except (TypeError, ValueError):
        return None, "source row must be a one-based physical line number"
    if row_num < 2:
        return None, "source row must be >= 2 because row 1 is the header"
    data_index = row_num - 2
    if data_index >= len(rows):
        return None, "source row is outside the table"
    if isinstance(column, int) or (isinstance(column, str) and column.isdigit()):
        col_index = int(column) - 1
    else:
        try:
            col_index = header.index(str(column))
        except ValueError:
            return None, "source column not found: " + str(column)
    if col_index < 0 or col_index >= len(header):
        return None, "source column index is outside the table"
    row = rows[data_index]
    if col_index >= len(row):
        return None, "source row has fewer columns than the header"
    return row[col_index], None


def parse_svg(path: Optional[Path]) -> Tuple[set, Dict[str, ET.Element], str, Optional[str], List[str]]:
    if path is None:
        return set(), {}, "", "SVG file not found", []
    try:
        tree = ET.parse(str(path))
        root = tree.getroot()
        elements: Dict[str, ET.Element] = {}
        duplicates: List[str] = []
        text_parts: List[str] = []
        for el in root.iter():
            eid = el.attrib.get("id")
            if eid:
                if eid in elements:
                    duplicates.append(eid)
                else:
                    elements[eid] = el
            if el.tag.rsplit("}", 1)[-1] in ("text", "tspan") and el.text:
                text_parts.append(el.text)
        return set(elements), elements, " ".join(text_parts), None, sorted(set(duplicates))
    except Exception as exc:
        return set(), {}, "", "SVG parse failed: " + str(exc), []


def element_colors(el: ET.Element) -> set:
    colors = set()
    for node in el.iter():
        for attr in ("fill", "stroke"):
            val = node.attrib.get(attr)
            if val:
                colors.add(val.strip().lower())
        style = node.attrib.get("style", "")
        for key, val in re.findall(r"(?:^|;)\s*(fill|stroke)\s*:\s*([^;]+)", style, re.I):
            colors.add(val.strip().lower())
    return colors


def normalize_color(value: Any) -> str:
    s = str(value or "").strip().lower()
    if len(s) == 4 and s.startswith("#"):
        return "#" + "".join(ch * 2 for ch in s[1:])
    return s


def unit_in_label(unit: str, label: str) -> bool:
    """Check a unit as a whole token so 'g' does not match inside 'Growth'."""
    unit, label = (unit or "").strip(), (label or "")
    if not unit or not label:
        return False
    pattern = r"(?<![0-9A-Za-z])" + re.escape(unit) + r"(?![0-9A-Za-z])"
    return re.search(pattern, label, re.IGNORECASE) is not None


def validate_result(result: dict, source_root: Optional[str], svg_arg: Optional[str]) -> dict:
    result_dir = os.path.dirname(os.path.abspath(result.get("_result_path", os.getcwd())))
    series, values = flatten_content_map(result.get("content_map"))
    source_cache: Dict[str, Tuple[List[str], List[List[Any]], str]] = {}
    embedded = embedded_table(result)

    # Resolve source tables referenced by the map; an embedded copy is a
    # secondary fallback, not proof that the external original was read.
    source_files = set()
    for item in values:
        cell = source_cell_for(item)
        if cell and cell.get("file"):
            source_files.add(str(cell["file"]))
    for item in series:
        file_name = item.get("source_file") or item.get("file")
        if file_name:
            source_files.add(str(file_name))
    if isinstance(result.get("source_table"), dict) and result["source_table"].get("file"):
        source_files.add(str(result["source_table"]["file"]))

    for name in source_files:
        p = resolve_path(name, source_root, result_dir)
        if p:
            try:
                h, r = read_delimited(p)
                source_cache[name] = (h, r, "external_file:" + str(p))
            except Exception as exc:
                source_cache[name] = ([], [], "external_file_error:" + str(exc))
        elif embedded:
            source_cache[name] = (embedded[0], embedded[1], "embedded_source_table_only")
        else:
            source_cache[name] = ([], [], "source_file_not_found")

    # SVG resolution
    svg_value = svg_arg
    if not svg_value:
        editable = result.get("editable_source")
        if isinstance(editable, dict):
            svg_value = editable.get("svg")
    svg_path = resolve_path(str(svg_value), source_root, result_dir) if svg_value else None
    if svg_path is None and svg_value:
        p = Path(str(svg_value))
        if p.is_absolute() and p.is_file():
            svg_path = p
    svg_ids, svg_elements, svg_text, svg_error, duplicate_svg_ids = parse_svg(svg_path)

    source_checks = []
    valid_values = []
    for index, item in enumerate(values):
        cell = source_cell_for(item)
        entry = {"index": index, "element_id": item.get("element_id"), "series": item.get("series"),
                 "source_cell": cell, "source_value": None, "mapped_value": item.get("value"),
                 "source_match": False, "embedded_match": None, "source_status": "missing_source_cell"}
        if cell:
            file_name = str(cell.get("file") or (result.get("source_table") or {}).get("file") or "")
            data = source_cache.get(file_name)
            if data and data[0]:
                actual, err = get_cell(data[0], data[1], cell.get("row"), cell.get("column"))
                if err:
                    entry["source_status"] = err
                else:
                    entry["source_value"] = actual
                    if data[2] == "embedded_source_table_only":
                        entry["source_status"] = data[2]
                        entry["embedded_match"] = close_num(actual, item.get("value"))
                        # An embedded copy is useful for consistency checks but
                        # is not an independent read of the original source.
                        entry["source_match"] = False
                    else:
                        entry["source_status"] = data[2]
                        entry["source_match"] = close_num(actual, item.get("value"))
            elif data:
                entry["source_status"] = data[2]
        source_checks.append(entry)
        if entry["source_match"]:
            valid_values.append(item)

    # Verify that each declared series column exists in its actual source table.
    series_checks = []
    default_source_file = (result.get("source_table") or {}).get("file") if isinstance(result.get("source_table"), dict) else None
    referenced_files = {str((source_cell_for(v) or {}).get("file")) for v in values if (source_cell_for(v) or {}).get("file")}
    inferred_source_file = next(iter(referenced_files)) if len(referenced_files) == 1 else None
    for item in series:
        file_name = str(item.get("source_file") or item.get("file") or default_source_file or inferred_source_file or "")
        data = source_cache.get(file_name) if file_name else None
        column = item.get("data_col")
        if data and data[0]:
            column_ok = str(column) in data[0]
            series_checks.append({"series": item.get("series"), "source_file": file_name,
                                  "data_col": column, "column_exists": column_ok,
                                  "source_status": data[2], "match": column_ok})
        else:
            series_checks.append({"series": item.get("series"), "source_file": file_name or None,
                                  "data_col": column, "column_exists": False,
                                  "source_status": data[2] if data else "source_file_not_resolved", "match": False})

    # SVG IDs must identify the actual independently editable group/element.
    svg_checks = []
    id_candidates = []
    for s in series:
        if s.get("element_id"):
            id_candidates.append(("series", s.get("series"), s.get("element_id")))
    for v in values:
        if v.get("element_id"):
            id_candidates.append(("value", v.get("series"), v.get("element_id")))
    for level, label, eid in id_candidates:
        svg_checks.append({"level": level, "label": label, "element_id": eid, "exists": str(eid) in svg_ids})

    # Legend semantics: series, categories, or none. A universal equality
    # between legend items and x-axis categories is deliberately not assumed.
    checks_in = result.get("compliance_checks") if isinstance(result.get("compliance_checks"), dict) else {}
    legend_in = checks_in.get("legend_count", {}) if isinstance(checks_in, dict) else {}

    def build_legend_check(spec: dict) -> dict:
        panel_filter = spec.get("panel")
        basis_local = str(spec.get("basis", "series")).lower()
        local_series = [x for x in series if panel_filter is None or x.get("panel", "panel-1") == panel_filter]
        local_values = [x for x in values if panel_filter is None or x.get("panel", "panel-1") == panel_filter]
        if basis_local == "none":
            expected_local = []
        elif basis_local == "categories":
            expected_local = sorted({str(v.get("category")) for v in local_values if v.get("category") is not None})
        else:
            names = {str(x.get("series")) for x in local_series if x.get("series") is not None}
            if not names:
                names = {str(v.get("series")) for v in local_values if v.get("series") is not None}
            expected_local = sorted(names)
        raw_items = spec.get("legend_items", [])
        if isinstance(raw_items, int):
            actual_items = []
            actual_count = raw_items
        else:
            actual_items = [str(x) for x in raw_items] if isinstance(raw_items, list) else []
            actual_count = len(actual_items)
        try:
            expected_local_count = int(spec.get("expected_count", len(expected_local)))
        except (TypeError, ValueError):
            expected_local_count = len(expected_local)
        count_ok = actual_count == expected_local_count
        label_ok = (basis_local == "none" and not actual_items) or (bool(actual_items) and set(actual_items) == set(expected_local))
        text_ok = all(label in svg_text for label in actual_items) if actual_items and svg_path else None
        return {"panel": panel_filter or "all", "basis": basis_local,
                "legend_items": actual_items if not isinstance(raw_items, int) else actual_count,
                "expected_items": expected_local, "expected_count": expected_local_count,
                "count_match": count_ok, "label_match": label_ok,
                "labels_found_in_svg_text": text_ok,
                "match": bool(count_ok and label_ok and text_ok is not False)}

    if isinstance(legend_in, dict) and isinstance(legend_in.get("panels"), list):
        legend_items = [build_legend_check(x) for x in legend_in["panels"] if isinstance(x, dict)]
        legend_check = {"items": legend_items, "all_match": bool(legend_items) and all(x["match"] for x in legend_items),
                        "match": bool(legend_items) and all(x["match"] for x in legend_items)}
    elif isinstance(legend_in, list):
        legend_items = [build_legend_check(x) for x in legend_in if isinstance(x, dict)]
        legend_check = {"items": legend_items, "all_match": bool(legend_items) and all(x["match"] for x in legend_items),
                        "match": bool(legend_items) and all(x["match"] for x in legend_items)}
    else:
        legend_spec = legend_in if isinstance(legend_in, dict) else {}
        legend_check = build_legend_check(legend_spec)
        legend_check["all_match"] = legend_check["match"]

    default_legend_basis = str(legend_in.get("basis", "series")).lower() if isinstance(legend_in, dict) else "series"
    panel_legend_basis = {}
    if isinstance(legend_in, dict) and isinstance(legend_in.get("panels"), list):
        for item in legend_in["panels"]:
            if isinstance(item, dict) and item.get("panel") is not None:
                panel_legend_basis[str(item["panel"])] = str(item.get("basis", default_legend_basis)).lower()
    elif isinstance(legend_in, list):
        for item in legend_in:
            if isinstance(item, dict) and item.get("panel") is not None:
                panel_legend_basis[str(item["panel"])] = str(item.get("basis", default_legend_basis)).lower()

    def basis_for_panel(panel_value: Any) -> str:
        return panel_legend_basis.get(str(panel_value), default_legend_basis)

    # Color mapping checks the declared color against the referenced SVG
    # element's real fill/stroke. A legend swatch may be a descendant of a group.
    color_checks = []
    raw_colors = checks_in.get("color_mapping", []) if isinstance(checks_in, dict) else []
    if isinstance(raw_colors, list):
        for cm in raw_colors:
            if not isinstance(cm, dict):
                continue
            eid = str(cm.get("element_id", ""))
            color = normalize_color(cm.get("color"))
            el = svg_elements.get(eid)
            found = element_colors(el) if el is not None else set()
            color_present = bool(color and color in {normalize_color(c) for c in found})
            label = str(cm.get("legend", ""))
            label_present = (label in svg_text) if label and svg_path else None
            color_checks.append({"element_id": eid, "panel": cm.get("panel", "panel-1"),
                                 "basis": cm.get("basis", basis_for_panel(cm.get("panel", "panel-1"))),
                                 "series": cm.get("series"), "category": cm.get("category"),
                                 "legend": label, "color": color, "element_exists": el is not None,
                                 "color_present_in_svg": color_present, "legend_text_present": label_present,
                                 "match": bool(el is not None and color_present and label_present is not False)})

    # Recompute axis ranges from mapped source values grouped by panel/axis.
    # A category axis (no numeric values mapped to it) is checked against the
    # declared label order instead of a numeric range, because the Skill asks
    # for category labels and their order to be verified as well.
    axis_checks = []
    axis_in = checks_in.get("axis_check", []) if isinstance(checks_in, dict) else []
    if isinstance(axis_in, list):
        for ax in axis_in:
            if not isinstance(ax, dict):
                continue
            panel = ax.get("panel")
            axis_name = ax.get("axis", ax.get("axis_id", "y"))
            selected = []
            for v in values:
                if panel is not None and v.get("panel", "panel-1") != panel:
                    continue
                if v.get("axis", "y") != axis_name:
                    continue
                d = as_decimal(v.get("value"))
                if d is not None:
                    selected.append(d)
            if not selected:
                actual_categories: List[str] = []
                for v in values:
                    if panel is not None and v.get("panel", "panel-1") != panel:
                        continue
                    category = v.get("category")
                    if category is not None and str(category) not in actual_categories:
                        actual_categories.append(str(category))
                declared = ax.get("categories")
                declared_list = [str(x) for x in declared] if isinstance(declared, (list, tuple)) else None
                categories_match = bool(declared_list is not None and declared_list == actual_categories)
                axis_label_key = "xlabel" if str(axis_name).lower() == "x" else "ylabel"
                axis_label = str(ax.get(axis_label_key, ax.get("axis_label", "")))
                axis_checks.append({
                    "panel": panel or "panel-1", "axis": axis_name, "axis_kind": "categorical",
                    "actual_categories": actual_categories, "declared_categories": declared_list,
                    "categories_match": categories_match, "axis_label": axis_label or None,
                    "status": "checked" if declared_list is not None else "categorical_axis_requires_categories_list",
                    "match": categories_match,
                })
                continue
            actual_range = [str(min(selected)), str(max(selected))]
            declared_data = ax.get("data_range")
            axis_range = ax.get("axis_range")
            range_match = False
            covers = False
            if isinstance(declared_data, (list, tuple)) and len(declared_data) == 2:
                range_match = close_num(declared_data[0], actual_range[0]) and close_num(declared_data[1], actual_range[1])
            if isinstance(axis_range, (list, tuple)) and len(axis_range) == 2 and selected:
                lo, hi = as_decimal(axis_range[0]), as_decimal(axis_range[1])
                if lo is not None and hi is not None and lo <= hi:
                    covers = lo <= min(selected) and hi >= max(selected)
            unit = str(ax.get("unit", "")).strip()
            axis_label_key = "xlabel" if str(axis_name).lower() == "x" else "ylabel"
            axis_label = str(ax.get(axis_label_key, ax.get("axis_label", "")))
            unit_match = unit_in_label(unit, axis_label) if unit else None
            axis_checks.append({"panel": panel or "panel-1", "axis": axis_name, "axis_kind": "numeric",
                                "actual_source_range": actual_range, "declared_data_range_match": range_match,
                                "axis_range": axis_range, "covers_source_values": covers,
                                "unit": unit or None, "unit_in_label": unit_match,
                                "match": bool(range_match and covers and unit_match is not False)})

    chart_spec = result.get("chart_spec") if isinstance(result.get("chart_spec"), dict) else {}
    chart_type = str(result.get("chart_type") or chart_spec.get("type", "")).lower()
    colors_expected = any(v.get("color") for v in values)
    axes_expected = chart_type not in ("pie", "donut", "wordcloud") and any(v.get("axis", "y") not in (None, "none") for v in values)

    # Require complete color and axis coverage, including every panel and twin axis.
    expected_color_keys = set()
    if colors_expected:
        for value_item in values:
            if not value_item.get("color"):
                continue
            panel_value = value_item.get("panel", "panel-1")
            key_value = value_item.get("category") if basis_for_panel(panel_value) == "categories" else value_item.get("series")
            if key_value is not None:
                expected_color_keys.add(str(panel_value) + "|" + str(key_value))
    provided_color_keys = set()
    for color_item in color_checks:
        panel_value = color_item.get("panel", "panel-1")
        item_basis = str(color_item.get("basis", basis_for_panel(panel_value))).lower()
        key_value = color_item.get("category") if item_basis == "categories" else color_item.get("series")
        if key_value is not None:
            provided_color_keys.add(str(panel_value) + "|" + str(key_value))
    color_coverage = {"expected_keys": sorted(expected_color_keys), "provided_keys": sorted(provided_color_keys),
                      "complete": expected_color_keys.issubset(provided_color_keys)}

    expected_axes = {(str(v.get("panel", "panel-1")), str(v.get("axis", "y"))) for v in values
                     if as_decimal(v.get("value")) is not None and v.get("axis", "y") not in (None, "none")}
    provided_axes = {(str(a.get("panel", "panel-1")), str(a.get("axis", a.get("axis_id", "y"))))
                     for a in axis_in if isinstance(a, dict)}
    axis_coverage = {"expected_panel_axes": [list(x) for x in sorted(expected_axes)],
                     "provided_panel_axes": [list(x) for x in sorted(provided_axes)],
                     "missing_panel_axes": [list(x) for x in sorted(expected_axes - provided_axes)],
                     "complete": expected_axes.issubset(provided_axes)}

    # Validate first/middle/last (or only) samples against the full value map.
    sampling_checks = []
    sampling_in = checks_in.get("value_sampling", []) if isinstance(checks_in, dict) else []
    if isinstance(sampling_in, list):
        for sample in sampling_in:
            if not isinstance(sample, dict):
                continue
            target = source_cell_for(sample)
            series_name = sample.get("series")
            panel = sample.get("panel", "panel-1")
            match_entry = None
            for v in values:
                if series_name is not None and v.get("series") != series_name:
                    continue
                if v.get("panel", "panel-1") != panel:
                    continue
                c = source_cell_for(v)
                if target and c and str(c.get("file")) == str(target.get("file")) and str(c.get("row")) == str(target.get("row")) and str(c.get("column")) == str(target.get("column")):
                    match_entry = v
                    break
            element_id_match = bool(match_entry and sample.get("element_id") and
                                    str(sample.get("element_id")) == str(match_entry.get("element_id")))
            value_match = bool(match_entry and sample.get("on_chart_value") is not None
                                and close_num(sample.get("source_value"), match_entry.get("value"))
                                and close_num(sample.get("on_chart_value"), match_entry.get("value")))
            mapped_ok = bool(element_id_match and value_match)
            sampling_checks.append({"series": series_name, "panel": panel, "position": sample.get("position", sample.get("pos")),
                                    "source_cell": target, "element_id": sample.get("element_id"),
                                    "element_id_match": element_id_match, "mapped_value_match": value_match,
                                    "match": mapped_ok})

    # Check sampling coverage for each series/panel. For 1 value use only;
    # for 2 use first/last; for >=3 require first/middle/last.
    coverage = []
    groups: Dict[Tuple[str, str], List[dict]] = {}
    for v in values:
        key = (str(v.get("series", "unnamed")), str(v.get("panel", "panel-1")))
        groups.setdefault(key, []).append(v)
    supplied = {}
    for sc in sampling_checks:
        key = (str(sc.get("series", "unnamed")), str(sc.get("panel", "panel-1")))
        supplied.setdefault(key, set()).add(str(sc.get("position")))
    for key, items in groups.items():
        ordered = sorted(items, key=lambda x: int((source_cell_for(x) or {}).get("row", 0) or 0))
        required = {"only"} if len(ordered) == 1 else ({"first", "last"} if len(ordered) == 2 else {"first", "middle", "last"})
        got = supplied.get(key, set())
        expected_by_position = {}
        if len(ordered) == 1:
            expected_by_position["only"] = ordered[0]
        elif len(ordered) == 2:
            expected_by_position["first"] = ordered[0]
            expected_by_position["last"] = ordered[-1]
        else:
            expected_by_position["first"] = ordered[0]
            expected_by_position["middle"] = ordered[len(ordered) // 2]
            expected_by_position["last"] = ordered[-1]
        position_matches = {}
        for sample in sampling_checks:
            if str(sample.get("series", "unnamed")) == key[0] and str(sample.get("panel", "panel-1")) == key[1]:
                pos = str(sample.get("position"))
                target = sample.get("source_cell") or {}
                expected_item = expected_by_position.get(pos)
                expected_cell = source_cell_for(expected_item) if expected_item else None
                same_cell = bool(expected_cell and target and
                                 str(expected_cell.get("file")) == str(target.get("file")) and
                                 str(expected_cell.get("row")) == str(target.get("row")) and
                                 str(expected_cell.get("column")) == str(target.get("column")))
                position_matches[pos] = bool(sample.get("match") and same_cell)
        complete = required.issubset(got) and all(position_matches.get(pos, False) for pos in required)
        coverage.append({"series": key[0], "panel": key[1], "required_positions": sorted(required),
                         "provided_positions": sorted(got), "position_matches": position_matches,
                         "complete": complete})

    expected_value_count = result.get("expected_value_count")
    if expected_value_count is None and isinstance(result.get("chart_spec"), dict):
        expected_value_count = result["chart_spec"].get("expected_value_count")
    try:
        expected_value_count = int(expected_value_count) if expected_value_count is not None else None
    except (TypeError, ValueError):
        expected_value_count = None
    value_count_check = {"expected_value_count": expected_value_count, "mapped_value_count": len(values),
                         "status": "checked" if expected_value_count is not None else "not_provided",
                         "match": (len(values) == expected_value_count) if expected_value_count is not None else None}

    checks = {
        "expected_value_coverage": value_count_check,
        "series_column_validation": {"total": len(series_checks), "items": series_checks,
                                      "all_match": bool(series_checks) and all(x["match"] for x in series_checks)},
        "source_cell_validation": {"total": len(source_checks), "matched": sum(1 for x in source_checks if x["source_match"]),
                                   "embedded_only_matches": sum(1 for x in source_checks if x.get("embedded_match")),
                                   "items": source_checks, "all_match": bool(source_checks) and all(x["source_match"] for x in source_checks)},
        "svg_element_validation": {"svg": str(svg_path) if svg_path else None, "parse_error": svg_error,
                                    "total": len(svg_checks), "items": svg_checks,
                                    "duplicate_svg_ids": duplicate_svg_ids,
                                    "all_exist": bool(svg_checks) and all(x["exists"] for x in svg_checks) and not duplicate_svg_ids},
        "legend_count": legend_check,
        "color_mapping": {"total": len(color_checks), "items": color_checks, "coverage": color_coverage,
                           "status": "checked" if color_checks else ("missing_required_mapping" if colors_expected else "not_applicable"),
                           "all_match": (all(x["match"] for x in color_checks) and color_coverage["complete"]) if color_checks else not colors_expected},
        "axis_check": {"total": len(axis_checks), "items": axis_checks, "coverage": axis_coverage,
                       "status": "checked" if axis_checks else ("missing_required_axis_check" if axes_expected else "not_applicable"),
                       "all_match": (all(x["match"] for x in axis_checks) and axis_coverage["complete"]) if axis_checks else not axes_expected},
        "value_sampling": {"total": len(sampling_checks), "items": sampling_checks,
                           "coverage": coverage,
                           "all_match": bool(sampling_checks) and all(x["match"] for x in sampling_checks) and all(x["complete"] for x in coverage)},
    }
    failures = []
    for name, check in checks.items():
        if isinstance(check, dict) and check.get("all_match") is False:
            failures.append(name)
        if name == "legend_count" and check.get("match") is False:
            failures.append(name)
        if name == "expected_value_coverage" and check.get("match") is False:
            failures.append(name)
        if name == "svg_element_validation" and check.get("all_exist") is False:
            failures.append(name)
    return {"status": "pass" if not failures else "fail", "failures": sorted(set(failures)), "checks": checks,
            "scope_note": "This validator checks declared mappings and file-level evidence; it does not assess statistical-method validity, biological interpretation, or visual aesthetics."}


def main() -> int:
    ap = argparse.ArgumentParser(description="Independently validate source-value chart mappings and SVG references.")
    ap.add_argument("--result", required=True, help="Path to result.json")
    ap.add_argument("--source-root", default=None, help="Directory used to resolve relative source files")
    ap.add_argument("--svg", default=None, help="SVG path; defaults to editable_source.svg in result.json")
    ap.add_argument("--write", action="store_true", help="Write recomputed checks into result.json compliance_checks.validator")
    args = ap.parse_args()
    try:
        result = load_json(args.result)
        result["_result_path"] = os.path.abspath(args.result)
        report = validate_result(result, args.source_root, args.svg)
        result.pop("_result_path", None)
        if args.write:
            if "compliance_checks" not in result:
                raise ValueError("compliance_checks is absent from result; refusing to add a field outside the case contract")
            compliance = result["compliance_checks"]
            if not isinstance(compliance, dict):
                raise ValueError("compliance_checks is not an object; refusing to overwrite the case contract")
            compliance["validator"] = report
            tmp = args.result + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(result, f, ensure_ascii=False, indent=2)
                f.write("\n")
            os.replace(tmp, args.result)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["status"] == "pass" else 1
    except Exception as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
