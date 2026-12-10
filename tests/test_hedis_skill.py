#!/usr/bin/env python3
"""
Unit, Integration, and Adversarial Test Suite for Clinical Chart HEDIS/QRS Extraction Skill.

Runs automated verification on:
1. Full JSON Schema conformity against schemas/hedis_extraction_schema.json.
2. Referential integrity: every verbatim_text exists in source .txt and .pdf documents.
3. Strict ISO calendar date validation (YYYY-MM-DD) and single-patient context isolation.
4. Care gap mathematical accounting and measure-list reconciliation.
5. scripts/validate_extraction.py API, CLI, cross-platform cp1252/ASCII stdio, and adversarial inputs.
"""

import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

# Paths
BASE_DIR = Path(__file__).resolve().parent.parent
TEST_CHARTS_DIR = BASE_DIR / "test_charts"
SCHEMAS_DIR = BASE_DIR / "schemas"
SCRIPTS_DIR = BASE_DIR / "scripts"
VALIDATOR_SCRIPT = SCRIPTS_DIR / "validate_extraction.py"
DEFAULT_SCHEMA_FILE = SCHEMAS_DIR / "hedis_extraction_schema.json"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import validate_extraction as validator  # noqa: E402


def load_json(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def load_text(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return f.read()


def _clean_subprocess_env(**overrides):
    """Build a minimal, isolated environment so ambient shell vars never leak into CLI tests."""
    env = {}
    for key in ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "HOME"):
        if key in os.environ:
            env[key] = os.environ[key]
    env.update(overrides)
    return env


def _extract_pdf_pages(pdf_path):
    """Extract per-page text from a PDF using pypdf or pdftotext if available."""
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(str(pdf_path))
        return [page.extract_text() or "" for page in reader.pages]
    except ImportError:
        pass

    if shutil.which("pdftotext"):
        output = subprocess.check_output(
            ["pdftotext", "-layout", str(pdf_path), "-"],
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        pages = [p for p in output.split("\x0c") if p.strip()]
        return pages
    return None


def collect_verbatim_provenances(obj, path="ROOT"):
    """Recursively collect all provenance objects from extracted JSON."""
    provenances = []
    if isinstance(obj, dict):
        if "provenance" in obj and isinstance(obj["provenance"], dict):
            provenances.append((path, obj["provenance"]))
        for k, v in obj.items():
            if k == "provenance":
                continue
            provenances.extend(collect_verbatim_provenances(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            provenances.extend(collect_verbatim_provenances(item, f"{path}[{idx}]"))
    return provenances


class BaseExtractionTestCase(unittest.TestCase):
    """Base test case providing shared assertions for chart extraction audits."""

    VALID_STATUSES = {"CLOSED_MET", "OPEN_GAP", "EXCLUDED", "NOT_APPLICABLE"}

    @classmethod
    def setUpClass(cls):
        cls.schema = load_json(DEFAULT_SCHEMA_FILE)

    def assert_referential_integrity(self, extraction_data, source_text):
        """Assert that all verbatim quotes are non-empty and exist in source."""
        provenances = collect_verbatim_provenances(extraction_data)
        self.assertGreater(len(provenances), 0, "No provenance entries found to verify.")

        norm_source = " ".join(source_text.split())
        failures = []

        for ctx, prov in provenances:
            verbatim = prov.get("verbatim_text", "")
            self.assertIsInstance(verbatim, str, f"Non-string verbatim_text at {ctx}")
            norm_verb = " ".join(verbatim.split())
            self.assertTrue(norm_verb, f"Empty/whitespace verbatim_text found at {ctx}")

            if verbatim not in source_text and norm_verb not in norm_source:
                failures.append(f"[{ctx}] Quote not found in source text: '{verbatim}'")

        self.assertEqual(
            len(failures),
            0,
            f"Referential integrity violations ({len(failures)}):\n" + "\n".join(failures),
        )

    def assert_date_formats(self, extraction_data):
        """Assert all date_of_service and date_of_birth are valid calendar YYYY-MM-DD strings."""
        provenances = collect_verbatim_provenances(extraction_data)
        for ctx, prov in provenances:
            dos = prov.get("date_of_service", "")
            self.assertTrue(
                validator.is_valid_iso_date(dos),
                f"[{ctx}] Invalid date_of_service '{dos}', must be valid calendar YYYY-MM-DD",
            )

        dob = extraction_data.get("patient_profile", {}).get("date_of_birth", "")
        self.assertTrue(
            validator.is_valid_iso_date(dob),
            f"Invalid patient date_of_birth '{dob}', must be valid calendar YYYY-MM-DD",
        )

    def assert_care_gap_math(self, extraction_data):
        """Assert total_measures_evaluated == closed + open + excluded (+ not_applicable)."""
        cg = extraction_data.get("care_gaps_summary", {})
        total = cg.get("total_measures_evaluated", 0)
        closed = cg.get("closed_gaps_count", 0)
        opened = cg.get("open_gaps_count", 0)
        excluded = cg.get("excluded_count", 0)
        not_applicable = cg.get("not_applicable_count", 0)

        self.assertEqual(
            total,
            closed + opened + excluded + not_applicable,
            f"Care gap math mismatch: total ({total}) != closed ({closed}) + "
            f"open ({opened}) + excluded ({excluded}) + not_applicable ({not_applicable})",
        )

        open_action_items = cg.get("open_action_items", [])
        self.assertEqual(
            len(open_action_items),
            opened,
            f"open_action_items count ({len(open_action_items)}) does not match open_gaps_count ({opened})",
        )

    def assert_schema_core_sections(self, extraction_data):
        """Assert extraction payload conforms to schemas/hedis_extraction_schema.json."""
        schema_errors = validator.validate_against_schema(extraction_data, self.schema)
        self.assertEqual(
            schema_errors,
            [],
            "Schema validation failed:\n" + "\n".join(schema_errors),
        )

        for measure in extraction_data.get("hedis_quality_measures", []):
            self.assertIn(
                measure["status"],
                self.VALID_STATUSES,
                f"Invalid measure status '{measure['status']}' in measure {measure.get('measure_id')}",
            )

    def assert_pdf_fixture_parity(self, extraction_data, pdf_path, expected_signature):
        """Assert bundled PDF has 4 pages, intact signature, and all verbatim quotes."""
        pages = _extract_pdf_pages(pdf_path)
        if pages is None:
            self.skipTest("Neither pypdf nor pdftotext is installed")

        self.assertEqual(
            len(pages),
            extraction_data["document_metadata"]["total_pages"],
            f"{pdf_path.name} page count mismatch",
        )
        full_pdf_text = "\n".join(pages)
        self.assertIn(
            expected_signature,
            " ".join(pages[-1].split()),
            f"Signature missing from last page of {pdf_path.name}",
        )
        self.assert_referential_integrity(extraction_data, full_pdf_text)


class TestChart1EleanorVance(BaseExtractionTestCase):
    """Tests for Chart 1: Eleanor Vance (Diabetes, Hypertension, Preventive)."""

    def setUp(self):
        self.json_data = load_json(TEST_CHARTS_DIR / "chart_1_extraction.json")
        self.chart_text = load_text(TEST_CHARTS_DIR / "chart_1_eleanor_vance.txt")
        self.pdf_path = TEST_CHARTS_DIR / "chart_1_eleanor_vance.pdf"

    def test_schema_and_dates(self):
        self.assert_schema_core_sections(self.json_data)
        self.assert_date_formats(self.json_data)

    def test_referential_integrity(self):
        self.assert_referential_integrity(self.json_data, self.chart_text)

    def test_pdf_fixture_parity(self):
        self.assert_pdf_fixture_parity(
            self.json_data, self.pdf_path, "Sarah Jenkins, MD | NPI: 1497820134"
        )

    def test_care_gap_math(self):
        self.assert_care_gap_math(self.json_data)

    def test_clinical_rules_diabetes_and_vitals(self):
        measures = {m["measure_id"]: m for m in self.json_data["hedis_quality_measures"]}
        self.assertIn("GSD", measures)
        self.assertEqual(measures["GSD"]["status"], "CLOSED_MET")

        # KED: Missing uACR -> OPEN_GAP
        self.assertIn("KED", measures)
        self.assertEqual(measures["KED"]["status"], "OPEN_GAP")

        # Blood Pressure: lowest confirmed repeat sitting 126/76 -> CBP CLOSED_MET
        self.assertIn("CBP", measures)
        self.assertEqual(measures["CBP"]["status"], "CLOSED_MET")

        # Mammogram (BCS) & Colonoscopy (COL) -> CLOSED_MET
        self.assertEqual(measures["BCS"]["status"], "CLOSED_MET")
        self.assertEqual(measures["COL"]["status"], "CLOSED_MET")


class TestChart2MarcusThorne(BaseExtractionTestCase):
    """Tests for Chart 2: Marcus Thorne (Post-Discharge, CVD, Osteoporosis)."""

    def setUp(self):
        self.json_data = load_json(TEST_CHARTS_DIR / "chart_2_extraction.json")
        self.chart_text = load_text(TEST_CHARTS_DIR / "chart_2_marcus_thorne.txt")
        self.pdf_path = TEST_CHARTS_DIR / "chart_2_marcus_thorne.pdf"

    def test_schema_and_dates(self):
        self.assert_schema_core_sections(self.json_data)
        self.assert_date_formats(self.json_data)

    def test_referential_integrity(self):
        self.assert_referential_integrity(self.json_data, self.chart_text)

    def test_pdf_fixture_parity(self):
        self.assert_pdf_fixture_parity(
            self.json_data, self.pdf_path, "Helen Mirren, MD | NPI: 1290384711"
        )

    def test_care_gap_math(self):
        self.assert_care_gap_math(self.json_data)

    def test_clinical_rules_transition_and_cvd(self):
        measures = {m["measure_id"]: m for m in self.json_data["hedis_quality_measures"]}

        # TRC-MRP: Post-discharge med rec performed within 30 days -> CLOSED_MET
        self.assertIn("TRC-MRP", measures)
        self.assertEqual(measures["TRC-MRP"]["status"], "CLOSED_MET")

        # SPC: Statin therapy (Atorvastatin 80 mg) -> CLOSED_MET
        self.assertIn("SPC", measures)
        self.assertEqual(measures["SPC"]["status"], "CLOSED_MET")

        # OMW: Osteoporosis management gap after fracture -> OPEN_GAP
        self.assertIn("OMW", measures)
        self.assertEqual(measures["OMW"]["status"], "OPEN_GAP")


class TestChart3BeatriceSoto(BaseExtractionTestCase):
    """Tests for Chart 3: Beatrice Soto (Preventive Screenings, SDOH)."""

    def setUp(self):
        self.json_data = load_json(TEST_CHARTS_DIR / "chart_3_extraction.json")
        self.chart_text = load_text(TEST_CHARTS_DIR / "chart_3_beatrice_soto.txt")
        self.pdf_path = TEST_CHARTS_DIR / "chart_3_beatrice_soto.pdf"

    def test_schema_and_dates(self):
        self.assert_schema_core_sections(self.json_data)
        self.assert_date_formats(self.json_data)

    def test_referential_integrity(self):
        self.assert_referential_integrity(self.json_data, self.chart_text)

    def test_pdf_fixture_parity(self):
        self.assert_pdf_fixture_parity(
            self.json_data, self.pdf_path, "Camille Dubois, MD | NPI: 1679023481"
        )

    def test_care_gap_math(self):
        self.assert_care_gap_math(self.json_data)

    def test_clinical_rules_preventive_and_sdoh(self):
        measures = {m["measure_id"]: m for m in self.json_data["hedis_quality_measures"]}

        # Preventive triple screen (COL, BCS, CCS) -> CLOSED_MET
        self.assertEqual(measures["COL"]["status"], "CLOSED_MET")
        self.assertEqual(measures["BCS"]["status"], "CLOSED_MET")
        self.assertEqual(measures["CCS"]["status"], "CLOSED_MET")

        # SDOH (SNS-E) screening & intervention -> CLOSED_MET
        self.assertIn("SNS-E", measures)
        self.assertEqual(measures["SNS-E"]["status"], "CLOSED_MET")


class TestValidateExtractionCLIAndAdversarial(unittest.TestCase):
    """Direct API, CLI, encoding, and adversarial regression tests for scripts/validate_extraction.py."""

    CHART_PAIRS = (
        ("chart_1_extraction.json", "chart_1_eleanor_vance.txt"),
        ("chart_2_extraction.json", "chart_2_marcus_thorne.txt"),
        ("chart_3_extraction.json", "chart_3_beatrice_soto.txt"),
    )

    def setUp(self):
        self.chart1_json = TEST_CHARTS_DIR / "chart_1_extraction.json"
        self.chart1_txt = TEST_CHARTS_DIR / "chart_1_eleanor_vance.txt"
        self.chart1_data = load_json(self.chart1_json)

    def _run_cli(self, *args, env=None):
        return subprocess.run(
            [sys.executable, str(VALIDATOR_SCRIPT), *map(str, args)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env if env is not None else _clean_subprocess_env(),
            check=False,
        )

    def _write_temp_json(self, tmpdir, payload, encoding="utf-8"):
        path = Path(tmpdir) / "payload.json"
        if isinstance(payload, str):
            path.write_text(payload, encoding=encoding)
        else:
            path.write_text(json.dumps(payload), encoding=encoding)
        return path

    def test_all_bundled_charts_pass_api_and_cli(self):
        for json_name, txt_name in self.CHART_PAIRS:
            jpath = TEST_CHARTS_DIR / json_name
            tpath = TEST_CHARTS_DIR / txt_name
            self.assertTrue(validator.validate_extraction(str(jpath), str(tpath)))
            res = self._run_cli(jpath, tpath)
            self.assertEqual(res.returncode, 0, msg=res.stdout + res.stderr)
            self.assertIn("[OK]", res.stdout)

    def test_cli_cp1252_and_ascii_console_encoding_safety(self):
        for env_overrides in (
            {"PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"},
            {"LC_ALL": "C", "PYTHONIOENCODING": "ascii", "PYTHONUTF8": "0"},
        ):
            env = _clean_subprocess_env(**env_overrides)
            ok_res = self._run_cli(self.chart1_json, self.chart1_txt, env=env)
            self.assertEqual(ok_res.returncode, 0, msg=ok_res.stdout + ok_res.stderr)
            self.assertNotIn("UnicodeEncodeError", ok_res.stderr)

            # Verify failure path also prints cleanly under restrictive encodings.
            with tempfile.TemporaryDirectory() as tmpdir:
                bad = copy.deepcopy(self.chart1_data)
                bad["hedis_quality_measures"][0]["provenance"]["verbatim_text"] = "NONEXISTENT — QUOTE"
                bad_path = self._write_temp_json(tmpdir, bad)
                fail_res = self._run_cli(bad_path, self.chart1_txt, env=env)
                self.assertEqual(fail_res.returncode, 1)
                self.assertNotIn("UnicodeEncodeError", fail_res.stderr)

    def test_invalid_schema_path_fails_closed(self):
        self.assertFalse(
            validator.validate_extraction(
                str(self.chart1_json),
                str(self.chart1_txt),
                schema_path="/nonexistent/schema.json",
            )
        )
        res = self._run_cli(
            self.chart1_json, self.chart1_txt, "--schema", "/nonexistent/schema.json"
        )
        self.assertEqual(res.returncode, 1)
        self.assertIn("Failed to load schema", res.stderr)

    def test_whitespace_only_verbatim_text_rejected(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            bad = copy.deepcopy(self.chart1_data)
            bad["vital_signs"][0]["provenance"]["verbatim_text"] = "   \n\t  "
            bad_path = self._write_temp_json(tmpdir, bad)
            self.assertFalse(validator.validate_extraction(str(bad_path), str(self.chart1_txt)))

    def test_impossible_dates_and_trailing_newlines_rejected(self):
        bad_dates = ("2026-02-30", "2026-99-99", "2026-03-30\n", "03/30/2026", 20260330)
        with tempfile.TemporaryDirectory() as tmpdir:
            for bad_date in bad_dates:
                bad = copy.deepcopy(self.chart1_data)
                bad["vital_signs"][0]["provenance"]["date_of_service"] = bad_date
                bad_path = self._write_temp_json(tmpdir, bad)
                self.assertFalse(
                    validator.validate_extraction(str(bad_path), str(self.chart1_txt)),
                    f"Expected failure for date_of_service={bad_date!r}",
                )

            bad_dob = copy.deepcopy(self.chart1_data)
            bad_dob["patient_profile"]["date_of_birth"] = "1954-02-30"
            bad_dob_path = self._write_temp_json(tmpdir, bad_dob)
            self.assertFalse(validator.validate_extraction(str(bad_dob_path), str(self.chart1_txt)))

    def test_empty_shell_zero_provenances_rejected(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            shell = {
                "patient_profile": {
                    "verbatim_name": "VANCE, ELEANOR V.",
                    "date_of_birth": "1954-11-14",
                    "identifiers": [],
                }
            }
            shell_path = self._write_temp_json(tmpdir, shell)
            self.assertFalse(validator.validate_extraction(str(shell_path), str(self.chart1_txt)))

    def test_care_gap_math_and_bool_int_rejected(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            # 1. Total mismatch
            bad_total = copy.deepcopy(self.chart1_data)
            bad_total["care_gaps_summary"]["total_measures_evaluated"] = 999
            p1 = self._write_temp_json(tmpdir, bad_total)
            self.assertFalse(validator.validate_extraction(str(p1), str(self.chart1_txt)))

            # 2. open_action_items mismatch
            bad_items = copy.deepcopy(self.chart1_data)
            bad_items["care_gaps_summary"]["open_action_items"] = []
            p2 = self._write_temp_json(tmpdir, bad_items)
            self.assertFalse(validator.validate_extraction(str(p2), str(self.chart1_txt)))

            # 3. Boolean accepted as integer (True == 1)
            bad_bool = copy.deepcopy(self.chart1_data)
            bad_bool["care_gaps_summary"]["open_gaps_count"] = True
            p3 = self._write_temp_json(tmpdir, bad_bool)
            self.assertFalse(validator.validate_extraction(str(p3), str(self.chart1_txt)))

            # 4. Measure status count mismatch
            bad_status = copy.deepcopy(self.chart1_data)
            bad_status["hedis_quality_measures"][0]["status"] = "EXCLUDED"
            p4 = self._write_temp_json(tmpdir, bad_status)
            self.assertFalse(validator.validate_extraction(str(p4), str(self.chart1_txt)))

    def test_malformed_types_and_non_object_roots_fail_without_crash(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            for raw in ("[]", "null", "{invalid json"):
                p = self._write_temp_json(tmpdir, raw)
                self.assertFalse(validator.validate_extraction(str(p), str(self.chart1_txt)))

            mutations = [
                lambda d: d.__setitem__("patient_profile", None),
                lambda d: d.__setitem__("care_gaps_summary", []),
                lambda d: d["vital_signs"][0].__setitem__("provenance", None),
                lambda d: d["vital_signs"][0]["provenance"].__setitem__("verbatim_text", 12345),
            ]
            for mutate in mutations:
                bad = copy.deepcopy(self.chart1_data)
                mutate(bad)
                p = self._write_temp_json(tmpdir, bad)
                self.assertFalse(validator.validate_extraction(str(p), str(self.chart1_txt)))

    def test_utf8_bom_json_passes_and_binary_pdf_or_missing_files_fail_cleanly(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            bom_path = self._write_temp_json(tmpdir, self.chart1_data, encoding="utf-8-sig")
            self.assertTrue(validator.validate_extraction(str(bom_path), str(self.chart1_txt)))

        pdf_res = self._run_cli(self.chart1_json, TEST_CHARTS_DIR / "chart_1_eleanor_vance.pdf")
        self.assertEqual(pdf_res.returncode, 1)
        self.assertNotIn("Traceback", pdf_res.stderr)
        self.assertIn("PDF", pdf_res.stderr)

        missing_res = self._run_cli(self.chart1_json, "/nonexistent/chart.txt")
        self.assertEqual(missing_res.returncode, 1)
        self.assertNotIn("Traceback", missing_res.stderr)

    def test_cross_patient_context_isolation_rejected(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            swapped = copy.deepcopy(self.chart1_data)
            swapped["patient_profile"]["verbatim_name"] = "THORNE, MARCUS A."
            swapped["patient_profile"]["date_of_birth"] = "1948-03-22"
            swapped["patient_profile"]["verbatim_dob"] = "03/22/1948"
            p = self._write_temp_json(tmpdir, swapped)
            self.assertFalse(validator.validate_extraction(str(p), str(self.chart1_txt)))

    def test_nested_list_of_lists_and_missing_required_provenance_rejected(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            nested = copy.deepcopy(self.chart1_data)
            nested["extra_nested"] = [
                [
                    {
                        "provenance": {
                            "source_file": "chart_1_eleanor_vance.txt",
                            "section_or_page": "Page 1",
                            "verbatim_text": "HALLUCINATED QUOTE NOT IN CHART",
                            "date_of_service": "BAD-DATE",
                        }
                    }
                ]
            ]
            p1 = self._write_temp_json(tmpdir, nested)
            self.assertFalse(validator.validate_extraction(str(p1), str(self.chart1_txt)))

            missing_prov = copy.deepcopy(self.chart1_data)
            del missing_prov["hedis_quality_measures"][0]["provenance"]
            p2 = self._write_temp_json(tmpdir, missing_prov)
            self.assertFalse(validator.validate_extraction(str(p2), str(self.chart1_txt)))

    def test_schema_enum_violation_rejected(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            bad_enum = copy.deepcopy(self.chart1_data)
            bad_enum["assessments_and_care_planning"]["depression_screening"][
                "score_interpretation"
            ] = "Minimal"
            p = self._write_temp_json(tmpdir, bad_enum)
            self.assertFalse(validator.validate_extraction(str(p), str(self.chart1_txt)))

    def test_cli_rejects_extra_unexpected_args(self):
        res = self._run_cli(self.chart1_json, self.chart1_txt, "unexpected_extra_arg")
        self.assertNotEqual(res.returncode, 0)

    def test_skill_md_example_json_conforms_to_schema(self):
        skill_text = load_text(BASE_DIR / "SKILL.md")
        match = re.search(r"```json\s*(\{.*?\})\s*```", skill_text, re.DOTALL)
        self.assertIsNotNone(match, "Could not find JSON example block in SKILL.md")
        example_data = json.loads(match.group(1))
        schema = load_json(DEFAULT_SCHEMA_FILE)
        schema_errors = validator.validate_against_schema(example_data, schema)
        self.assertEqual(schema_errors, [], "\n".join(schema_errors))

        cg = example_data["care_gaps_summary"]
        self.assertEqual(
            cg["total_measures_evaluated"],
            cg["closed_gaps_count"] + cg["open_gaps_count"] + cg["excluded_count"],
        )
        self.assertEqual(len(cg["open_action_items"]), cg["open_gaps_count"])


def run_all_tests():
    """Run all tests with a descriptive header and summary."""
    print("=" * 80)
    print("RUNNING HEDIS EXTRACTION SKILL TEST SUITE")
    print("=" * 80)
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return result.wasSuccessful()


if __name__ == "__main__":
    success = run_all_tests()
    sys.exit(0 if success else 1)
