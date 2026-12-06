"""Lab results: the guide, row checks, imports from Claude and the CSV route."""

import io
import re
from datetime import date, timedelta

from healthsync import labs
from healthsync.collectors import labs_csv
from healthsync.db.models import LabResult, Upload, session_scope
from tests.test_web import PASS, _csrf, web  # noqa: F401  (fixture)


def test_guide_variants():
    csv_guide, mcp_guide = labs.guide("csv"), labs.guide("mcp")
    for g in (csv_guide, mcp_guide):
        assert "delivery" not in g and "{{" not in g
        assert "| Hemoglobin A1c | HbA1c" in g  # table generated from labs.ANALYTES
    assert "healthsync-labs-" in csv_guide
    assert csv_guide.index("add_lab_results") < csv_guide.index("## Where the results come from")  # connector first
    assert "do not upload anything through the healthsync website" in mcp_guide
    assert "dry_run" in mcp_guide and "header row exactly" not in mcp_guide


def test_guide_example_imports_with_the_csv_reader():
    block = re.search(r"```csv\n(.*?)```", labs.guide("csv"), re.S).group(1)
    rows = labs_csv.parse_text(block)
    assert [r["analyte"] for r in rows] == ["LDL cholesterol", "HDL cholesterol", "Hemoglobin A1c", "Glucose, urine"]
    assert rows[0]["value_num"] == 128 and rows[0]["flag"] == "H" and rows[3]["value_num"] is None
    assert {r["source"] for r in rows} == {"portal", "pdf"}


def test_check_row():
    ok, why = labs.check_row({"collected": "2025-03-14", "analyte": " hba1c ", "value": "5.6", "flag": "h"})
    assert why is None and ok["analyte"] == "Hemoglobin A1c" and ok["flag"] == "H" and ok["test"] == "Hemoglobin A1c"
    assert labs.check_row({"collected": "03/14/2025", "analyte": "LDL", "value": "1"})[1].startswith("collected must be")
    future = (date.today() + timedelta(days=3)).isoformat()
    assert labs.check_row({"collected": future, "analyte": "LDL", "value": "1"})[1] == "collected is in the future"
    assert labs.check_row({"collected": "2025-03-14", "analyte": "LDL", "value": ""})[1] == "value is empty"
    assert "flag must be" in labs.check_row({"collected": "2025-03-14", "analyte": "LDL", "value": "1", "flag": "HIGH!"})[1]
    assert "longer than 32" in labs.check_row({"collected": "2025-03-14", "analyte": "LDL", "value": "x" * 40})[1]
    assert labs.standard_analyte("LDL-C") == "LDL cholesterol" and labs.standard_analyte("Ferritin") == "Ferritin"


def test_add_results(db):
    rows = [
        {"collected": "2025-03-14", "test": "Lipid panel", "analyte": "LDL", "value": "128", "units": "mg/dL"},
        {"collected": "2025-03-14", "test": "Lipid panel", "analyte": "LDL-C", "value": "128"},  # same after renaming
        {"collected": "2025-03-14", "test": "Lipid panel", "analyte": "HDL", "value": "52"},
        {"collected": "bad", "analyte": "TSH", "value": "1.7"},
    ]
    with session_scope() as s:
        dry = labs.add_results(s, rows, dry_run=True)
    assert (dry["added"], len(dry["rejected"])) == (2, 2) and dry["renamed_to_standard"] == ["HDL cholesterol", "LDL cholesterol"]
    with session_scope() as s:
        assert s.query(LabResult).count() == 0
        real = labs.add_results(s, rows)
    assert (real["added"], real["already_stored"], real["dates"]) == (2, 0, ["2025-03-14", "2025-03-14"])
    assert [r["row"] for r in real["rejected"]] == [1, 3]
    with session_scope() as s:
        again = labs.add_results(s, rows[:1])
    assert (again["added"], again["already_stored"]) == (0, 1)


def test_prompt_download_and_csv_upload(web):  # noqa: F811
    assert web.get("/labs/prompt.md").status_code == 302
    web.post("/login", data={"passphrase": PASS})
    r = web.get("/labs/prompt.md")
    assert r.status_code == 200 and "attachment" in r.headers["Content-Disposition"] and b"collected,test,analyte" in r.data
    assert b"download the lab prompt" in web.get("/upload").data
    assert b"download the lab prompt" in web.get("/charts/labs").data
    block = re.search(r"```csv\n(.*?)```", r.data.decode(), re.S).group(1).encode()
    up = web.post(
        "/upload",
        data={"csrf": _csrf(web), "kind": "auto", "file": (io.BytesIO(block), "healthsync-labs.csv")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"Read 4 lab results: 4 new." in up.data
    page = web.get("/charts/labs").data
    assert b"Measured once" in page and b"Hemoglobin A1c" in page  # one date each, so listed rather than charted


def test_mcp_import_is_logged(db):
    from healthsync.mcp_server.app import LabRow

    assert set(LabRow.model_fields) == {"collected", "analyte", "value", "test", "units", "ref_range", "flag", "ordering_doctor", "source"}
    with session_scope() as s:
        assert s.query(Upload).count() == 0


def test_labs_tab_sections_exact_names_and_single_results(db):
    from healthsync import charts

    rows = []
    for d, ldl, hdl, nonhdl in [("2024-07-19", 158, 37, 0), ("2025-12-01", 145, 37, 185), ("2026-07-09", 134, 38, 171)]:
        rows += [{"collected": d, "test": "Lipid panel", "analyte": "LDL", "value": str(ldl)},
                 {"collected": d, "test": "Lipid panel", "analyte": "HDL", "value": str(hdl)}]
        if nonhdl:
            rows.append({"collected": d, "test": "Lipid panel", "analyte": "Non-HDL cholesterol", "value": str(nonhdl)})
    rows += [{"collected": "2025-12-01", "analyte": "B12", "value": "240"}, {"collected": "2026-07-09", "analyte": "B12", "value": "855"},
             {"collected": "2026-07-09", "analyte": "TSH", "value": "1.73"}, {"collected": "2026-07-09", "analyte": "Mystery marker", "value": "4"},
             {"collected": "2025-12-01", "analyte": "Mystery marker", "value": "5"}]
    with session_scope() as s:
        labs.add_results(s, rows)
    with session_scope() as s:
        tab = charts.build(s, "labs")
    titles = [(c["type"], c["title"]) for c in tab]
    assert titles == [
        ("heading", "Lipids"), ("line", "LDL cholesterol"), ("line", "HDL cholesterol"), ("line", "Non-HDL cholesterol"),
        ("heading", "Vitamins and minerals"), ("line", "Vitamin B12"),
        ("heading", "Other"), ("line", "Mystery marker"),
        ("table", "Measured once"),
    ]
    hdl = next(c for c in tab if c["title"] == "HDL cholesterol")
    assert [p[1] for p in hdl["series"][0]["points"]] == [37, 37, 38]  # Non-HDL no longer leaks in
    assert [r[0] for r in tab[-1]["table"]["rows"]] == ["TSH"]


def test_reference_zones_are_well_formed():
    from healthsync.lab_references import REFERENCES

    for name, entries in REFERENCES.items():
        assert name in labs.ANALYTES, name
        for e in entries:
            zones = e["zones"]
            assert zones[0].get("min") is None and zones[-1].get("max") is None, name
            assert all(a["max"] == b["min"] for a, b in zip(zones, zones[1:], strict=False)), name
            assert {z["level"] for z in zones} <= {"good", "warning", "serious", "critical"}, name
            assert e["source"] and e["url"].startswith("https://"), name


def test_reference_lookup_units_and_sex():
    assert labs.unit_key("µmol/L") == labs.unit_key("umol/L") == "umol/l"
    assert labs.unit_key("uIU/mL") == labs.unit_key("mIU/L")
    assert labs.reference_for("TSH", "uIU/mL")["zones"][2]["label"] == "Normal"
    assert labs.reference_for("Lipoprotein(a)", "nmol/L")["unit"] == "nmol/L"
    assert labs.reference_for("Lipoprotein(a)", "mg/dL")["unit"] == "mg/dL"
    assert labs.reference_for("Lipoprotein(a)", "umol/L") is None  # no silent conversion
    assert labs.reference_for("HDL cholesterol", "mg/dL", "female")["zones"][0]["max"] == 50
    assert labs.reference_for("HDL cholesterol", "mg/dL", "male")["zones"][0]["max"] == 40
    assert labs.reference_for("HDL cholesterol", "mg/dL", "") is None  # sex-specific only
    assert labs.reference_for("Mystery marker", "mg/dL") is None


def test_lab_charts_get_zones_and_calculated_non_hdl(db, monkeypatch):
    from healthsync import charts, config

    monkeypatch.setenv("HEALTHSYNC_SEX", "male")
    config.get_settings.cache_clear()
    rows = []
    for d, total, hdl in [("2024-07-19", 252, 37), ("2025-12-01", 222, 37), ("2026-07-09", 209, 38)]:
        rows += [{"collected": d, "test": "Lipid panel", "analyte": "Total cholesterol", "value": str(total), "units": "mg/dL"},
                 {"collected": d, "test": "Lipid panel", "analyte": "HDL", "value": str(hdl), "units": "mg/dL"}]
    rows.append({"collected": "2026-07-09", "test": "Lipid panel", "analyte": "Non-HDL cholesterol", "value": "171", "units": "mg/dL"})
    rows.append({"collected": "2025-12-01", "analyte": "Lp(a)", "value": "87", "units": "nmol/L"})
    with session_scope() as s:
        labs.add_results(s, rows)
    with session_scope() as s:
        tab = charts.build(s, "labs")
    by = {c["title"]: c for c in tab if c["type"] != "heading"}
    hdl = by["HDL cholesterol"]
    assert hdl["zones"][0] == {"label": "Low", "max": 40, "level": "serious"} and "NCEP" in hdl["zone_source"]
    assert hdl["refs"] == []  # zones replace the plain reference lines
    non_hdl = by["Non-HDL cholesterol"]
    assert non_hdl["series"][0]["points"] == [["2024-07-19", 215.0, "calc"], ["2025-12-01", 185.0, "calc"], ["2026-07-09", 171.0]]
    assert [r[4] for r in non_hdl["table"]["rows"]] == ["calculated", "calculated", ""]
    assert "hollow points" in non_hdl["subtitle"]
    once = by["Measured once"]["table"]
    assert once["columns"][4] == "Zone" and once["rows"][0][4].startswith("Intermediate (National Lipid Association 2024")
