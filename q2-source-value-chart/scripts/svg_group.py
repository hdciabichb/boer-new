#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""List SVG ids, or wrap matching elements into one editable <g id="...">.

matplotlib gives every bar or wedge its own id but no series-level group, while
the traceability map needs an id for both levels. This tool performs that one
XML edit and re-parses the file to prove the result, so no hand-written regex
surgery is needed.

Standard library only.

Examples:
    python3 svg_group.py figure.svg --list
    python3 svg_group.py figure.svg --group series-control --match-prefix bar-control-
    python3 svg_group.py figure.svg --group series-control --ids bar-a,bar-b
    python3 svg_group.py figure.svg --check
"""
from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

SVG_NS = "http://www.w3.org/2000/svg"


def parse(path: str):
    ET.register_namespace("", SVG_NS)
    tree = ET.parse(path)
    return tree, tree.getroot()


def all_ids(root) -> list:
    return [el.attrib["id"] for el in root.iter() if el.attrib.get("id")]


def find(root, ids):
    wanted = set(ids)
    return [el for el in root.iter() if el.attrib.get("id") in wanted]


def main() -> int:
    ap = argparse.ArgumentParser(description="Inspect or group SVG element ids.")
    ap.add_argument("svg")
    ap.add_argument("--list", action="store_true", help="Print every id")
    ap.add_argument("--check", action="store_true", help="Report duplicate ids and exit non-zero if any")
    ap.add_argument("--group", default=None, help="New group id to create")
    ap.add_argument("--match-prefix", default=None, help="Group every element whose id starts with this prefix")
    ap.add_argument("--ids", default=None, help="Comma-separated ids to group")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    tree, root = parse(args.svg)
    ids = all_ids(root)

    if args.list:
        payload = {"count": len(ids), "ids": ids}
        print(json.dumps(payload, ensure_ascii=False, indent=2) if args.json else "\n".join(ids))
        return 0

    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if args.check and not args.group:
        payload = {"duplicate_ids": duplicates, "ok": not duplicates, "count": len(ids)}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if not duplicates else 1

    if not args.group or not (args.match_prefix or args.ids):
        ap.error("grouping needs --group plus --match-prefix or --ids")

    if args.group in ids:
        print(json.dumps({"status": "group_already_exists", "group": args.group}, ensure_ascii=False))
        return 1

    if args.ids:
        members = find(root, [x.strip() for x in args.ids.split(",") if x.strip()])
    else:
        members = [el for el in root.iter() if str(el.attrib.get("id", "")).startswith(args.match_prefix)]
    if not members:
        print(json.dumps({"status": "no_matching_elements", "group": args.group}, ensure_ascii=False))
        return 1

    parents = {child: parent for parent in root.iter() for child in parent}
    parent = parents.get(members[0])
    if parent is None:
        print(json.dumps({"status": "member_has_no_parent"}, ensure_ascii=False))
        return 1
    index = list(parent).index(members[0])
    group = ET.Element("{%s}g" % SVG_NS, {"id": args.group})
    moved = []
    for el in members:
        owner = parents.get(el)
        if owner is None:
            continue
        owner.remove(el)
        group.append(el)
        moved.append(el.attrib.get("id"))
    parent.insert(index, group)
    tree.write(args.svg, encoding="utf-8", xml_declaration=True)

    # Re-parse: the write must be readable and the group must really exist.
    _, check_root = parse(args.svg)
    after = all_ids(check_root)
    payload = {"status": "ok", "group": args.group, "moved": moved,
               "group_present": args.group in after, "ids_after": len(after)}
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload["group_present"] else 1


if __name__ == "__main__":
    sys.exit(main())
