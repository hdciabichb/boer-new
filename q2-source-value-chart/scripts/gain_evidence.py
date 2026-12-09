#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Measure evidence coverage from real chart artifacts and optional paired baseline.

No synthetic baseline is generated. A reduction rate is reported only when a
real baseline result from the same case, source fingerprint and expected value
count is supplied.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

from validate_chart import flatten_content_map, source_cell_for, validate_result


def load_result(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        value = json.load(f)
    if not isinstance(value, dict):
        raise ValueError("result root must be an object")
    value["_result_path"] = os.path.abspath(path)
    return value


def fingerprint_of(result: dict) -> Any:
    """Read the source-data fingerprint from the documented reproducibility keys.

    The Skill documents ``reproducibility.sha256`` as the normal place for the
    source hash, so the same value must be accepted there as well as in the
    explicit ``data_fingerprint``/``source_fingerprint`` aliases. Without this,
    a genuine paired baseline would be reported as ``not_comparable``.
    """
    holders = [result.get("reproducibility"), result.get("run_metadata"), result]
    keys = ("data_fingerprint", "source_fingerprint", "sha256", "source_sha256", "data_sha256")
    for holder in holders:
        if not isinstance(holder, dict):
            continue
        for key in keys:
            value = holder.get(key)
            if value:
                text = str(value).strip().lower()
                return text[len("sha256:"):] if text.startswith("sha256:") else text
    return None


def count_verified(result: dict, source_root: str = None) -> dict:
    report = validate_result(result, source_root, None)
    _, values = flatten_content_map(result.get("content_map"))
    source_check = report["checks"]["source_cell_validation"]
    svg_check = report["checks"]["svg_element_validation"]
    source_items = source_check.get("items", [])
    verified = sum(1 for item in source_items if item.get("source_match"))
    valid_value_ids = {str(item.get("element_id")) for item in svg_check.get("items", [])
                       if item.get("level") == "value" and item.get("exists")}
    fully_verified = sum(1 for item in source_items
                         if item.get("source_match") and item.get("element_id") is not None
                         and str(item.get("element_id")) in valid_value_ids)
    expected = result.get("expected_value_count")
    if expected is None and isinstance(result.get("chart_spec"), dict):
        expected = result["chart_spec"].get("expected_value_count")
    try:
        expected = int(expected) if expected is not None else None
    except (TypeError, ValueError):
        expected = None
    manual_review = max(0, expected - fully_verified) if expected is not None else None
    run_meta = result.get("run_metadata") if isinstance(result.get("run_metadata"), dict) else {}
    elapsed = result.get("elapsed_seconds")
    if elapsed is None:
        elapsed = run_meta.get("elapsed_seconds")
    reproducibility = result.get("reproducibility") if isinstance(result.get("reproducibility"), dict) else {}
    return {
        "case_id": result.get("case_id"),
        "source_fingerprint": fingerprint_of(result),
        "expected_value_count": expected,
        "mapped_value_count": len(values),
        "source_verified_value_count": verified,
        "fully_verified_value_count": fully_verified,
        "source_verification_rate": round(verified / len(values), 4) if values else None,
        "fully_verified_rate": round(fully_verified / len(values), 4) if values else None,
        "manual_review_items": manual_review,
        "svg_element_ids_checked": svg_check.get("total", 0),
        "svg_element_ids_present": sum(1 for x in svg_check.get("items", []) if x.get("exists")),
        "failed_validator_checks": report.get("failures", []),
        "elapsed_seconds": elapsed,
    }


def paired_comparison(skill: dict, baseline: dict) -> dict:
    mismatches = []
    for key in ("case_id", "source_fingerprint", "expected_value_count"):
        if skill.get(key) is None or baseline.get(key) is None or skill.get(key) != baseline.get(key):
            mismatches.append(key)
    if mismatches:
        return {"status": "not_comparable", "reason": "paired runs do not share the same case, source fingerprint and expected_value_count", "mismatched_fields": mismatches}
    if skill.get("manual_review_items") is None or baseline.get("manual_review_items") is None:
        return {"status": "not_measurable", "reason": "expected_value_count is missing; manual-review reduction cannot be computed"}
    b = baseline["manual_review_items"]
    s = skill["manual_review_items"]
    result = {"status": "measured", "baseline_manual_review_items": b, "skill_manual_review_items": s,
              "manual_review_items_reduced": b - s,
              "reduction_rate": round((b - s) / b, 4) if b else None}
    be, se = baseline.get("elapsed_seconds"), skill.get("elapsed_seconds")
    try:
        if be is not None and se is not None:
            be, se = float(be), float(se)
            result["baseline_elapsed_seconds"] = be
            result["skill_elapsed_seconds"] = se
            result["elapsed_seconds_saved"] = be - se
            result["elapsed_reduction_rate"] = round((be - se) / be, 4) if be else None
    except (TypeError, ValueError):
        pass
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description="Measure traceability coverage; compare only against a real paired baseline result.")
    ap.add_argument("--result", default="/app/output/result.json", help="Skill run result.json")
    ap.add_argument("--source-root", default="/app/work", help="Source data root for resolving relative paths")
    ap.add_argument("--baseline-result", default=None, help="Actual baseline Agent result.json for the same case and source version")
    ap.add_argument("--write", action="store_true", help="Write gain_evidence into the Skill result")
    args = ap.parse_args()
    try:
        skill_result = load_result(args.result)
        skill_metrics = count_verified(skill_result, args.source_root)
        output: Dict[str, Any] = {"method": "observed_source_cell_and_svg_validation", "skill": skill_metrics,
                                  "comparison": {"status": "not_run", "reason": "No real paired baseline result was supplied; no gain or reduction is claimed."}}
        if args.baseline_result:
            baseline_result = load_result(args.baseline_result)
            baseline_metrics = count_verified(baseline_result, args.source_root)
            output["baseline"] = baseline_metrics
            output["comparison"] = paired_comparison(skill_metrics, baseline_metrics)
        output["limitations"] = [
            "This script counts verifiable source-cell mappings and SVG IDs; it does not estimate human effort from text frequency.",
            "A reduction rate requires a real baseline run with identical case_id, source_fingerprint and expected_value_count.",
            "Elapsed-time savings are reported only when both runs contain measured elapsed_seconds.",
        ]
        if args.write:
            skill_result.pop("_result_path", None)
            skill_result["gain_evidence"] = output
            tmp = args.result + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(skill_result, f, ensure_ascii=False, indent=2)
                f.write("\n")
            os.replace(tmp, args.result)
            output["written_to_result"] = True
        print(json.dumps(output, ensure_ascii=False, indent=2))
        # A non-comparable baseline is not a tool execution failure.
        return 0
    except Exception as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
