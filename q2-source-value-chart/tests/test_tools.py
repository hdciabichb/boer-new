import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
VALIDATOR = SCRIPTS / "validate_chart.py"
GAIN = SCRIPTS / "gain_evidence.py"
RENDER = SCRIPTS / "render_svg.py"
GROUP = SCRIPTS / "svg_group.py"
FONT = SCRIPTS / "font_probe.py"


def write_csv(path, text):
    path.write_text(text, encoding="utf-8")


def png_chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def make_png(path, visible=True, dpi=300, with_phys=True):
    w, h = 120, 90
    rows = []
    for y in range(h):
        row = bytearray()
        for x in range(w):
            if visible and 20 <= x < 50 and 20 <= y < 50:
                row.extend((10, 20, 30))
            else:
                row.extend((255, 255, 255))
        rows.append(b"\x00" + bytes(row))
    ppm = round(dpi / 0.0254)
    payload = b"\x89PNG\r\n\x1a\n"
    payload += png_chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    if with_phys:
        payload += png_chunk(b"pHYs", struct.pack(">IIB", ppm, ppm, 1))
    payload += png_chunk(b"IDAT", zlib.compress(b"".join(rows)))
    payload += png_chunk(b"IEND", b"")
    path.write_bytes(payload)


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def make_single_series_case(self):
        write_csv(self.d / "data.csv", "group,weight_g\ncontrol,12.3\ntreated_a,15.8\ntreated_b,9.4\n")
        svg = '''<svg xmlns="http://www.w3.org/2000/svg" width="600" height="400">
        <g id="series-weight"><rect id="bar-control" fill="#4C72B0"/><rect id="bar-a" fill="#4C72B0"/><rect id="bar-b" fill="#4C72B0"/></g>
        <text>weight</text><text>Weight (g)</text></svg>'''
        (self.d / "figure.svg").write_text(svg, encoding="utf-8")
        vals = []
        for row, cat, value, eid in [(2, "control", 12.3, "bar-control"), (3, "treated_a", 15.8, "bar-a"), (4, "treated_b", 9.4, "bar-b")]:
            vals.append({"series": "weight", "panel": "panel-1", "axis": "y", "element_id": eid,
                         "value": value, "source_cell": {"file": "data.csv", "row": row, "column": "weight_g"},
                         "category": cat, "color": "#4C72B0"})
        samples = []
        for pos, v in zip(("first", "middle", "last"), vals):
            samples.append({"series": "weight", "panel": "panel-1", "position": pos, "element_id": v["element_id"],
                            "source_cell": v["source_cell"], "source_value": v["value"], "on_chart_value": v["value"]})
        return {
            "case_id": "case-a", "expected_value_count": 3,
            "editable_source": {"svg": str(self.d / "figure.svg")},
            "content_map": {"series": [{"series": "weight", "element_id": "series-weight", "data_col": "weight_g", "unit": "g"}], "values": vals},
            "compliance_checks": {
                "legend_count": {"basis": "series", "legend_items": ["weight"]},
                "color_mapping": [{"element_id": "series-weight", "series": "weight", "color": "#4C72B0", "legend": "weight"}],
                "axis_check": [{"panel": "panel-1", "axis": "y", "data_range": [9.4, 15.8], "axis_range": [0, 18], "ylabel": "Weight (g)", "unit": "g"}],
                "value_sampling": samples,
            },
            "reproducibility": {"data_fingerprint": "sha256:abc"},
        }

    def run_validator(self, result):
        p = self.d / "result.json"
        p.write_text(json.dumps(result), encoding="utf-8")
        return subprocess.run([sys.executable, str(VALIDATOR), "--result", str(p), "--source-root", str(self.d),
                               "--svg", str(self.d / "figure.svg")], capture_output=True, text=True)

    def test_valid_source_map_passes(self):
        r = self.make_single_series_case()
        proc = self.run_validator(r)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["status"], "pass")

    def test_wrong_mapped_value_fails(self):
        r = self.make_single_series_case()
        r["content_map"]["values"][0]["value"] = 999
        proc = self.run_validator(r)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("source_cell_validation", json.loads(proc.stdout)["failures"])

    def test_wrong_sampling_position_fails(self):
        r = self.make_single_series_case()
        r["compliance_checks"]["value_sampling"][0]["source_cell"] = r["content_map"]["values"][1]["source_cell"]
        proc = self.run_validator(r)
        self.assertEqual(proc.returncode, 1)
        self.assertFalse(json.loads(proc.stdout)["checks"]["value_sampling"]["all_match"])

    def test_grouped_bar_legend_tracks_series_not_categories(self):
        write_csv(self.d / "grouped.csv", "category,Control,Treated\nA,1,2\nB,3,4\nC,5,6\n")
        ids = ["control-a", "control-b", "control-c", "treated-a", "treated-b", "treated-c"]
        rects = "".join(f'<rect id="{eid}" fill="{color}"/>' for eid, color in zip(ids, ["#336699"]*3 + ["#CC6633"]*3))
        svg = f'<svg xmlns="http://www.w3.org/2000/svg"><g id="series-control">{rects[:0]}</g><g id="series-treated"></g>{rects}<text>Control</text><text>Treated</text></svg>'
        # Put each series' rectangles in the matching groups for color checks.
        svg = '<svg xmlns="http://www.w3.org/2000/svg"><g id="series-control">' + ''.join(f'<rect id="{e}" fill="#336699"/>' for e in ids[:3]) + '</g><g id="series-treated">' + ''.join(f'<rect id="{e}" fill="#CC6633"/>' for e in ids[3:]) + '</g><text>Control</text><text>Treated</text></svg>'
        (self.d / "figure.svg").write_text(svg, encoding="utf-8")
        vals = []
        for series, col, color, start in [("Control", "Control", "#336699", 0), ("Treated", "Treated", "#CC6633", 3)]:
            for i, (cat, value) in enumerate(zip(("A", "B", "C"), ((1, 3, 5) if series == "Control" else (2, 4, 6)))):
                vals.append({"series": series, "panel": "panel-1", "axis": "y", "element_id": ids[start+i], "value": value,
                             "source_cell": {"file": "grouped.csv", "row": i+2, "column": col}, "category": cat, "color": color})
        samples = []
        for series in ("Control", "Treated"):
            group = [v for v in vals if v["series"] == series]
            for pos, v in zip(("first", "middle", "last"), group):
                samples.append({"series": series, "panel": "panel-1", "position": pos, "element_id": v["element_id"],
                                "source_cell": v["source_cell"], "source_value": v["value"], "on_chart_value": v["value"]})
        r = {"case_id": "grouped", "expected_value_count": 6, "chart_type": "bar",
             "editable_source": {"svg": str(self.d / "figure.svg")},
             "content_map": {"series": [{"series": "Control", "element_id": "series-control", "data_col": "Control"},
                                          {"series": "Treated", "element_id": "series-treated", "data_col": "Treated"}], "values": vals},
             "compliance_checks": {"legend_count": {"basis": "series", "legend_items": ["Control", "Treated"]},
                                   "color_mapping": [{"element_id": "series-control", "series": "Control", "color": "#336699", "legend": "Control"},
                                                     {"element_id": "series-treated", "series": "Treated", "color": "#CC6633", "legend": "Treated"}],
                                   "axis_check": [{"panel": "panel-1", "axis": "y", "data_range": [1, 6], "axis_range": [0, 7], "ylabel": "Value", "unit": ""}],
                                   "value_sampling": samples}}
        proc = self.run_validator(r)
        report = json.loads(proc.stdout)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(report["checks"]["legend_count"]["expected_count"], 2)
        self.assertNotEqual(report["checks"]["legend_count"]["expected_count"], 3)

    def test_gain_does_not_claim_unmeasured_baseline(self):
        r = self.make_single_series_case()
        result = self.d / "result.json"
        result.write_text(json.dumps(r), encoding="utf-8")
        proc = subprocess.run([sys.executable, str(GAIN), "--result", str(result), "--source-root", str(self.d)],
                              capture_output=True, text=True)
        out = json.loads(proc.stdout)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(out["comparison"]["status"], "not_run")
        self.assertNotIn("reduction_rate", out["comparison"])

    def test_gain_compares_only_matching_real_pair(self):
        r = self.make_single_series_case()
        skill = self.d / "skill.json"
        baseline = self.d / "baseline.json"
        skill.write_text(json.dumps(r), encoding="utf-8")
        b = {"case_id": "case-a", "expected_value_count": 3,
             "reproducibility": {"data_fingerprint": "sha256:abc"}}
        baseline.write_text(json.dumps(b), encoding="utf-8")
        proc = subprocess.run([sys.executable, str(GAIN), "--result", str(skill), "--baseline-result", str(baseline),
                               "--source-root", str(self.d)], capture_output=True, text=True)
        out = json.loads(proc.stdout)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(out["comparison"]["status"], "measured")
        self.assertEqual(out["comparison"]["baseline_manual_review_items"], 3)
        self.assertEqual(out["comparison"]["skill_manual_review_items"], 0)

    def test_png_visible_passes_and_blank_fails(self):
        visible, blank = self.d / "visible.png", self.d / "blank.png"
        make_png(visible, True)
        make_png(blank, False)
        ok = subprocess.run([sys.executable, str(RENDER), str(visible), "--check", "--dpi", "300", "--json"], capture_output=True, text=True)
        bad = subprocess.run([sys.executable, str(RENDER), str(blank), "--check", "--dpi", "300", "--json"], capture_output=True, text=True)
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertEqual(bad.returncode, 1)
        self.assertIn("image_blank_or_nearly_blank", json.loads(bad.stdout)["failures"])

    def test_renderer_exports_at_requested_dpi(self):
        svg = self.d / "physical.svg"
        svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="6in" height="4in" viewBox="0 0 600 400"><rect width="600" height="400" fill="#fff"/><rect x="20" y="20" width="100" height="100" fill="#000"/></svg>', encoding="utf-8")
        outdir = self.d / "rendered"
        proc = subprocess.run([sys.executable, str(RENDER), str(svg), "--outdir", str(outdir), "--png", "--dpi", "300", "--json"], capture_output=True, text=True)
        if proc.returncode != 0 and "none" in proc.stdout:
            self.skipTest("No SVG renderer installed in this environment")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        check = subprocess.run([sys.executable, str(RENDER), str(outdir / "physical.png"), "--check", "--min-width", "1700", "--min-height", "1100", "--dpi", "300", "--json"], capture_output=True, text=True)
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        stats = json.loads(check.stdout)
        self.assertGreaterEqual(stats["width"], 1700)
        self.assertAlmostEqual(stats["dpi_x"], 300, delta=1)

    def test_png_crc_corruption_fails(self):
        path = self.d / "corrupt.png"
        make_png(path, True)
        data = bytearray(path.read_bytes())
        data[29] ^= 0x01
        path.write_bytes(data)
        proc = subprocess.run([sys.executable, str(RENDER), str(path), "--check", "--json"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(json.loads(proc.stdout)["error"], "png_decode_failed")

    def test_missing_color_mapping_entry_fails(self):
        # Reuse a grouped-bar case: both series are colored, so both mappings are required.
        write_csv(self.d / "grouped.csv", "category,Control,Treated\nA,1,2\nB,3,4\nC,5,6\n")
        ids = ["c-a", "c-b", "c-c", "t-a", "t-b", "t-c"]
        svg = '<svg xmlns="http://www.w3.org/2000/svg"><g id="series-control">' + ''.join(f'<rect id="{e}" fill="#336699"/>' for e in ids[:3]) + '</g><g id="series-treated">' + ''.join(f'<rect id="{e}" fill="#CC6633"/>' for e in ids[3:]) + '</g><text>Control</text><text>Treated</text></svg>'
        (self.d / "figure.svg").write_text(svg, encoding="utf-8")
        vals = []
        for series, col, color, start, nums in [("Control", "Control", "#336699", 0, (1,3,5)), ("Treated", "Treated", "#CC6633", 3, (2,4,6))]:
            for i, (cat, value) in enumerate(zip(("A", "B", "C"), nums)):
                vals.append({"series": series, "panel": "panel-1", "axis": "y", "element_id": ids[start+i], "value": value,
                             "source_cell": {"file": "grouped.csv", "row": i+2, "column": col}, "category": cat, "color": color})
        samples=[]
        for series in ("Control", "Treated"):
            group=[v for v in vals if v["series"]==series]
            for pos,v in zip(("first","middle","last"),group):
                samples.append({"series":series,"panel":"panel-1","position":pos,"element_id":v["element_id"],"source_cell":v["source_cell"],"source_value":v["value"],"on_chart_value":v["value"]})
        r={"case_id":"grouped","expected_value_count":6,"editable_source":{"svg":str(self.d/"figure.svg")},
           "content_map":{"series":[{"series":"Control","element_id":"series-control","data_col":"Control"},{"series":"Treated","element_id":"series-treated","data_col":"Treated"}],"values":vals},
           "compliance_checks":{"legend_count":{"basis":"series","legend_items":["Control","Treated"]},
             "color_mapping":[{"element_id":"series-control","series":"Control","color":"#336699","legend":"Control"}],
             "axis_check":[{"panel":"panel-1","axis":"y","data_range":[1,6],"axis_range":[0,7],"ylabel":"Value"}],"value_sampling":samples}}
        proc=self.run_validator(r)
        report=json.loads(proc.stdout)
        self.assertEqual(proc.returncode,1)
        self.assertFalse(report["checks"]["color_mapping"]["all_match"])

    def test_missing_twin_axis_check_fails(self):
        r=self.make_single_series_case()
        r["content_map"]["values"][0]["axis"]="y1"
        r["content_map"]["values"][1]["axis"]="y1"
        r["content_map"]["values"][2]["axis"]="y2"
        r["compliance_checks"]["axis_check"]=[{"panel":"panel-1","axis":"y1","data_range":[12.3,15.8],"axis_range":[0,18],"ylabel":"Weight (g)","unit":"g"}]
        proc=self.run_validator(r)
        report=json.loads(proc.stdout)
        self.assertEqual(proc.returncode,1)
        self.assertEqual(report["checks"]["axis_check"]["coverage"]["missing_panel_axes"], [["panel-1","y2"]])


class RegressionTests(unittest.TestCase):
    """Cases that failed during acceptance review and must stay fixed."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        write_csv(self.d / "data.csv", "group,value\nA,1\nB,2\nC,3\n")
        svg = ('<svg xmlns="http://www.w3.org/2000/svg">'
               '<g id="series-v"><rect id="b-a" fill="#112233"/><rect id="b-b" fill="#112233"/>'
               '<rect id="b-c" fill="#112233"/></g>'
               '<text>v</text><text>Value</text><text>A</text><text>B</text><text>C</text></svg>')
        (self.d / "figure.svg").write_text(svg, encoding="utf-8")
        vals = [{"series": "v", "panel": "panel-1", "axis": "y", "element_id": eid, "value": value,
                 "source_cell": {"file": "data.csv", "row": row, "column": "value"},
                 "category": cat, "color": "#112233"}
                for eid, value, row, cat in [("b-a", 1, 2, "A"), ("b-b", 2, 3, "B"), ("b-c", 3, 4, "C")]]
        samples = [{"series": "v", "panel": "panel-1", "position": pos, "element_id": v["element_id"],
                    "source_cell": v["source_cell"], "source_value": v["value"], "on_chart_value": v["value"]}
                   for pos, v in zip(("first", "middle", "last"), vals)]
        self.base = {"case_id": "reg", "expected_value_count": 3, "chart_type": "bar",
                     "editable_source": {"svg": str(self.d / "figure.svg")},
                     "content_map": {"series": [{"series": "v", "element_id": "series-v", "data_col": "value"}],
                                     "values": vals},
                     "compliance_checks": {"legend_count": {"basis": "series", "legend_items": ["v"]},
                                           "color_mapping": [{"element_id": "series-v", "series": "v",
                                                              "color": "#112233", "legend": "v"}],
                                           "axis_check": [{"panel": "panel-1", "axis": "y", "data_range": [1, 3],
                                                           "axis_range": [0, 4], "ylabel": "Value", "unit": ""}],
                                           "value_sampling": samples}}

    def tearDown(self):
        self.tmp.cleanup()

    def run_validator(self, result):
        p = self.d / "result.json"
        p.write_text(json.dumps(result), encoding="utf-8")
        return subprocess.run([sys.executable, str(VALIDATOR), "--result", str(p), "--source-root", str(self.d),
                               "--svg", str(self.d / "figure.svg")], capture_output=True, text=True)

    def test_category_axis_check_passes_with_declared_order(self):
        r = json.loads(json.dumps(self.base))
        r["compliance_checks"]["axis_check"].append(
            {"panel": "panel-1", "axis": "x", "xlabel": "Group", "categories": ["A", "B", "C"]})
        proc = self.run_validator(r)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_category_axis_wrong_order_fails(self):
        r = json.loads(json.dumps(self.base))
        r["compliance_checks"]["axis_check"].append(
            {"panel": "panel-1", "axis": "x", "xlabel": "Group", "categories": ["B", "A", "C"]})
        self.assertEqual(self.run_validator(r).returncode, 1)

    def test_category_axis_without_categories_is_not_silently_passed(self):
        r = json.loads(json.dumps(self.base))
        r["compliance_checks"]["axis_check"].append({"panel": "panel-1", "axis": "x", "xlabel": "Group"})
        report = json.loads(self.run_validator(r).stdout)
        self.assertEqual(report["status"], "fail")
        entry = [a for a in report["checks"]["axis_check"]["items"] if a["axis"] == "x"][0]
        self.assertEqual(entry["status"], "categorical_axis_requires_categories_list")

    def test_unit_is_matched_as_whole_token(self):
        r = json.loads(json.dumps(self.base))
        r["compliance_checks"]["axis_check"][0]["unit"] = "g"
        r["compliance_checks"]["axis_check"][0]["ylabel"] = "Growth"
        self.assertEqual(self.run_validator(r).returncode, 1, "substring match must not pass 'g' in 'Growth'")
        r["compliance_checks"]["axis_check"][0]["ylabel"] = "Weight (g)"
        self.assertEqual(self.run_validator(r).returncode, 0)

    def test_gain_accepts_sha256_in_reproducibility(self):
        skill = self.d / "skill.json"
        baseline = self.d / "baseline.json"
        r = json.loads(json.dumps(self.base))
        r["reproducibility"] = {"sha256": "SHA256:ABCDEF"}
        skill.write_text(json.dumps(r), encoding="utf-8")
        baseline.write_text(json.dumps({"case_id": "reg", "expected_value_count": 3,
                                        "reproducibility": {"data_fingerprint": "abcdef"},
                                        "content_map": {"values": []}}), encoding="utf-8")
        proc = subprocess.run([sys.executable, str(GAIN), "--result", str(skill),
                               "--baseline-result", str(baseline), "--source-root", str(self.d)],
                              capture_output=True, text=True)
        out = json.loads(proc.stdout)
        self.assertEqual(out["comparison"]["status"], "measured", out["comparison"])

    def test_svg_group_creates_group_and_reports_ids(self):
        proc = subprocess.run([sys.executable, str(GROUP), str(self.d / "figure.svg"),
                               "--group", "series-new", "--ids", "b-a,b-b"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertTrue(json.loads(proc.stdout)["group_present"])
        listing = subprocess.run([sys.executable, str(GROUP), str(self.d / "figure.svg"), "--list", "--json"],
                                 capture_output=True, text=True)
        self.assertIn("series-new", json.loads(listing.stdout)["ids"])

    def test_svg_group_refuses_existing_id(self):
        proc = subprocess.run([sys.executable, str(GROUP), str(self.d / "figure.svg"),
                               "--group", "series-v", "--ids", "b-a"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(json.loads(proc.stdout)["status"], "group_already_exists")

    def test_pdf_check_reports_structural_failure(self):
        bad = self.d / "bad.pdf"
        bad.write_bytes(b"not a pdf at all")
        proc = subprocess.run([sys.executable, str(RENDER), str(bad), "--check", "--json"],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(json.loads(proc.stdout)["error"], "not_a_pdf")

    def test_png_without_dpi_metadata_fails_dpi_check(self):
        png = self.d / "nodpi.png"
        make_png(png, True, dpi=300, with_phys=False)
        proc = subprocess.run([sys.executable, str(RENDER), str(png), "--check", "--dpi", "300", "--json"],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("dpi_metadata_missing", json.loads(proc.stdout)["failures"])
        # Without --dpi the same file is still a valid image.
        ok = subprocess.run([sys.executable, str(RENDER), str(png), "--check", "--json"],
                            capture_output=True, text=True)
        self.assertEqual(ok.returncode, 0)

    def test_font_probe_runs_without_matplotlib_gracefully(self):
        proc = subprocess.run([sys.executable, str(FONT), "--text", "Weight (g)", "--json"],
                              capture_output=True, text=True)
        self.assertIn(proc.returncode, (0, 1, 2), proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertIn("status", payload)


if __name__ == "__main__":
    unittest.main(verbosity=2)
