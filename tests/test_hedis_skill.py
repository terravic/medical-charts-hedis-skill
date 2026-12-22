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
from datetime import date
from functools import lru_cache
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
TEST_CHARTS_DIR = BASE_DIR / "test_charts"
SCRIPTS_DIR = BASE_DIR / "scripts"
VALIDATOR_SCRIPT = SCRIPTS_DIR / "validate_extraction.py"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import validate_extraction as validator  # noqa: E402

DEFAULT_SCHEMA_FILE = Path(validator.DEFAULT_SCHEMA_PATH)

CHART_FIXTURES = {
    "chart_1": (
        "chart_1_extraction.json",
        "chart_1_eleanor_vance.txt",
        "chart_1_eleanor_vance.pdf",
        "Sarah Jenkins, MD | NPI: 1497820134",
    ),
    "chart_2": (
        "chart_2_extraction.json",
        "chart_2_marcus_thorne.txt",
        "chart_2_marcus_thorne.pdf",
        "Helen Mirren, MD | NPI: 1290384711",
    ),
    "chart_3": (
        "chart_3_extraction.json",
        "chart_3_beatrice_soto.txt",
        "chart_3_beatrice_soto.pdf",
        "Camille Dubois, MD | NPI: 1679023481",
    ),
}


def load_text(path):
    return Path(path).read_text(encoding="utf-8-sig")


def load_json(path):
    return json.loads(load_text(path))


@lru_cache(maxsize=1)
def _default_schema():
    return load_json(DEFAULT_SCHEMA_FILE)


def _clean_subprocess_env(**overrides):
    """Build a minimal, isolated environment so ambient shell vars never leak into CLI tests."""
    env = {
        key: os.environ[key]
        for key in (
            "PATH",
            "PATHEXT",
            "COMSPEC",
            "SYSTEMROOT",
            "WINDIR",
            "TEMP",
            "TMP",
            "HOME",
            "USERPROFILE",
            "PYTHONDONTWRITEBYTECODE",
        )
        if key in os.environ
    }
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
            timeout=30,
        )
        return [p for p in output.split("\x0c") if p.strip()]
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

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.schema = _default_schema()

    def assert_referential_integrity(self, extraction_data, source_text):
        """Assert that all verbatim quotes are non-empty and exist in source."""
        provenances = collect_verbatim_provenances(extraction_data)
        self.assertGreater(len(provenances), 0, "No provenance entries found to verify.")

        norm_source = None
        failures = []

        for ctx, prov in provenances:
            verbatim = prov.get("verbatim_text", "")
            self.assertIsInstance(verbatim, str, f"Non-string verbatim_text at {ctx}")
            self.assertTrue(verbatim.strip(), f"Empty/whitespace verbatim_text found at {ctx}")

            if verbatim in source_text:
                continue
            if norm_source is None:
                norm_source = " ".join(source_text.split())
            if " ".join(verbatim.split()) not in norm_source:
                failures.append(f"[{ctx}] Quote not found in source text: '{verbatim}'")

        self.assertEqual(
            len(failures),
            0,
            f"Referential integrity violations ({len(failures)}):\n" + "\n".join(failures),
        )

    def assert_date_formats(self, extraction_data):
        """Assert all date_of_service and date_of_birth are valid calendar YYYY-MM-DD strings."""
        for ctx, prov in collect_verbatim_provenances(extraction_data):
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
        summary = extraction_data.get("care_gaps_summary", {})
        total = summary.get("total_measures_evaluated", 0)
        closed = summary.get("closed_gaps_count", 0)
        opened = summary.get("open_gaps_count", 0)
        excluded = summary.get("excluded_count", 0)
        not_applicable = summary.get("not_applicable_count", 0)

        self.assertEqual(
            total,
            closed + opened + excluded + not_applicable,
            f"Care gap math mismatch: total ({total}) != closed ({closed}) + "
            f"open ({opened}) + excluded ({excluded}) + not_applicable ({not_applicable})",
        )

        open_action_items = summary.get("open_action_items", [])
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

    def assert_measure_statuses(self, extraction_data, expected_statuses):
        """Assert every expected HEDIS measure_id is present with its expected status."""
        measures = {m["measure_id"]: m for m in extraction_data["hedis_quality_measures"]}
        for measure_id, expected_status in expected_statuses.items():
            self.assertIn(measure_id, measures)
            self.assertEqual(measures[measure_id]["status"], expected_status)

    def assert_pdf_fixture_parity(self, extraction_data, pdf_path, expected_signature):
        """Assert bundled PDF page count matches metadata, signature is intact, and all quotes exist."""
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


class ChartFixtureTestMixin:
    """Shared fixture loading and contract tests for bundled read-only chart fixtures."""

    FIXTURE_KEY = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        json_name, txt_name, pdf_name, signature = CHART_FIXTURES[cls.FIXTURE_KEY]
        cls.json_data = load_json(TEST_CHARTS_DIR / json_name)
        cls.chart_text = load_text(TEST_CHARTS_DIR / txt_name)
        cls.pdf_path = TEST_CHARTS_DIR / pdf_name
        cls.expected_signature = signature

    def test_schema_and_dates(self):
        self.assert_schema_core_sections(self.json_data)
        self.assert_date_formats(self.json_data)

    def test_referential_integrity(self):
        self.assert_referential_integrity(self.json_data, self.chart_text)

    def test_pdf_fixture_parity(self):
        self.assert_pdf_fixture_parity(self.json_data, self.pdf_path, self.expected_signature)

    def test_care_gap_math(self):
        self.assert_care_gap_math(self.json_data)


class TestChart1EleanorVance(ChartFixtureTestMixin, BaseExtractionTestCase):
    """Tests for Chart 1: Eleanor Vance (Diabetes, Hypertension, Preventive)."""

    FIXTURE_KEY = "chart_1"

    def test_clinical_rules_diabetes_and_vitals(self):
        self.assert_measure_statuses(
            self.json_data,
            {
                # GSD: A1c 6.8% controlled; KED: missing uACR -> OPEN_GAP
                "GSD": "CLOSED_MET",
                "KED": "OPEN_GAP",
                # Blood Pressure: lowest confirmed repeat sitting 126/76 -> CBP CLOSED_MET
                "CBP": "CLOSED_MET",
                # Mammogram (BCS) & Colonoscopy (COL) -> CLOSED_MET
                "BCS": "CLOSED_MET",
                "COL": "CLOSED_MET",
            },
        )


class TestChart2MarcusThorne(ChartFixtureTestMixin, BaseExtractionTestCase):
    """Tests for Chart 2: Marcus Thorne (Post-Discharge, CVD, Osteoporosis)."""

    FIXTURE_KEY = "chart_2"

    def test_clinical_rules_transition_and_cvd(self):
        self.assert_measure_statuses(
            self.json_data,
            {
                # TRC-MRP: Post-discharge med rec performed within 30 days -> CLOSED_MET
                "TRC-MRP": "CLOSED_MET",
                # SPC: Statin therapy (Atorvastatin 80 mg) -> CLOSED_MET
                "SPC": "CLOSED_MET",
                # OMW: Osteoporosis management gap after fracture -> OPEN_GAP
                "OMW": "OPEN_GAP",
            },
        )


class TestChart3BeatriceSoto(ChartFixtureTestMixin, BaseExtractionTestCase):
    """Tests for Chart 3: Beatrice Soto (Preventive Screenings, SDOH)."""

    FIXTURE_KEY = "chart_3"

    def test_clinical_rules_preventive_and_sdoh(self):
        self.assert_measure_statuses(
            self.json_data,
            {
                # Preventive triple screen (COL, BCS, CCS) -> CLOSED_MET
                "COL": "CLOSED_MET",
                "BCS": "CLOSED_MET",
                "CCS": "CLOSED_MET",
                # SDOH (SNS-E) screening & intervention -> CLOSED_MET
                "SNS-E": "CLOSED_MET",
            },
        )


class TestValidateExtractionCLIAndAdversarial(unittest.TestCase):
    """Direct API, CLI, encoding, and adversarial regression tests for scripts/validate_extraction.py."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        json_name, txt_name, _, _ = CHART_FIXTURES["chart_1"]
        cls.chart1_json = TEST_CHARTS_DIR / json_name
        cls.chart1_txt = TEST_CHARTS_DIR / txt_name
        cls.chart1_data = load_json(cls.chart1_json)

    def setUp(self):
        tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(tmpdir.cleanup)
        self._tmpdir = Path(tmpdir.name)
        self._tmp_counter = 0

    def _run_cli(self, *args, env=None):
        return subprocess.run(
            [sys.executable, str(VALIDATOR_SCRIPT), *map(str, args)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env if env is not None else _clean_subprocess_env(),
            timeout=30,
            check=False,
        )

    def _write_temp_json(self, payload, encoding="utf-8"):
        path = self._tmpdir / f"payload_{self._tmp_counter}.json"
        self._tmp_counter += 1
        text = payload if isinstance(payload, str) else json.dumps(payload)
        path.write_text(text, encoding=encoding)
        return path

    def _validate_temp_json(self, payload, encoding="utf-8"):
        payload_path = self._write_temp_json(payload, encoding=encoding)
        return validator.validate_extraction(str(payload_path), str(self.chart1_txt))

    def _validate_chart1_mutation(self, mutator):
        mutated = copy.deepcopy(self.chart1_data)
        mutator(mutated)
        return self._validate_temp_json(mutated)

    def test_all_bundled_charts_pass_api_and_cli(self):
        for chart_key, (json_name, txt_name, _, _) in CHART_FIXTURES.items():
            with self.subTest(chart=chart_key):
                json_path = TEST_CHARTS_DIR / json_name
                txt_path = TEST_CHARTS_DIR / txt_name
                self.assertTrue(validator.validate_extraction(str(json_path), str(txt_path)))
                result = self._run_cli(json_path, txt_path)
                self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
                self.assertIn("[OK]", result.stdout)

    def test_cli_cp1252_and_ascii_console_encoding_safety(self):
        bad_payload = copy.deepcopy(self.chart1_data)
        bad_payload["hedis_quality_measures"][0]["provenance"]["verbatim_text"] = (
            "NONEXISTENT — QUOTE"
        )
        bad_path = self._write_temp_json(bad_payload)

        for env_overrides in (
            {"PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"},
            {"LC_ALL": "C", "PYTHONIOENCODING": "ascii", "PYTHONUTF8": "0"},
        ):
            with self.subTest(encoding=env_overrides["PYTHONIOENCODING"]):
                env = _clean_subprocess_env(**env_overrides)
                ok_result = self._run_cli(self.chart1_json, self.chart1_txt, env=env)
                self.assertEqual(ok_result.returncode, 0, msg=ok_result.stdout + ok_result.stderr)
                self.assertNotIn("UnicodeEncodeError", ok_result.stderr)

                # Verify failure path also prints cleanly under restrictive encodings.
                fail_result = self._run_cli(bad_path, self.chart1_txt, env=env)
                self.assertEqual(fail_result.returncode, 1)
                self.assertNotIn("UnicodeEncodeError", fail_result.stderr)

    def test_invalid_schema_path_fails_closed(self):
        missing_schema = self._tmpdir / "nonexistent_schema.json"
        self.assertFalse(
            validator.validate_extraction(
                str(self.chart1_json),
                str(self.chart1_txt),
                schema_path=str(missing_schema),
            )
        )
        result = self._run_cli(
            self.chart1_json, self.chart1_txt, "--schema", missing_schema
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("Failed to load schema", result.stderr)

        empty_override = self._run_cli(self.chart1_json, self.chart1_txt, "--schema", "")
        self.assertEqual(empty_override.returncode, 1)
        self.assertIn("Invalid schema path", empty_override.stderr)

    def test_whitespace_only_verbatim_text_rejected(self):
        def set_whitespace_quote(doc):
            doc["vital_signs"][0]["provenance"]["verbatim_text"] = "   \n\t  "

        self.assertFalse(self._validate_chart1_mutation(set_whitespace_quote))

    def test_impossible_dates_and_trailing_newlines_rejected(self):
        bad_dates = ("2026-02-30", "2026-99-99", "2026-03-30\n", "03/30/2026", 20260330)
        for bad_date in bad_dates:
            with self.subTest(date_of_service=bad_date):
                def set_bad_dos(doc, value=bad_date):
                    doc["vital_signs"][0]["provenance"]["date_of_service"] = value

                self.assertFalse(
                    self._validate_chart1_mutation(set_bad_dos),
                    f"Expected failure for date_of_service={bad_date!r}",
                )

        def set_bad_dob(doc):
            doc["patient_profile"]["date_of_birth"] = "1954-02-30"

        self.assertFalse(self._validate_chart1_mutation(set_bad_dob))

    def test_empty_shell_zero_provenances_rejected(self):
        shell = {
            "patient_profile": {
                "verbatim_name": "VANCE, ELEANOR V.",
                "date_of_birth": "1954-11-14",
                "identifiers": [],
            }
        }
        self.assertFalse(self._validate_temp_json(shell))

    def test_care_gap_math_and_bool_int_rejected(self):
        def set_total_mismatch(doc):
            doc["care_gaps_summary"]["total_measures_evaluated"] = 999

        def set_action_items_mismatch(doc):
            doc["care_gaps_summary"]["open_action_items"] = []

        def set_bool_as_int(doc):
            # Python treats bool as an int subclass (True == 1); validator must reject it.
            doc["care_gaps_summary"]["open_gaps_count"] = True

        def set_status_count_mismatch(doc):
            doc["hedis_quality_measures"][0]["status"] = "EXCLUDED"

        cases = (
            ("total_mismatch", set_total_mismatch),
            ("open_action_items_mismatch", set_action_items_mismatch),
            ("bool_rejected_as_int", set_bool_as_int),
            ("measure_status_mismatch", set_status_count_mismatch),
        )
        for case_name, mutator in cases:
            with self.subTest(case=case_name):
                self.assertFalse(self._validate_chart1_mutation(mutator))

    def test_malformed_types_and_non_object_roots_fail_without_crash(self):
        for raw in ("[]", "null", "{invalid json"):
            with self.subTest(raw_root=raw):
                self.assertFalse(self._validate_temp_json(raw))

        def set_null_profile(doc):
            doc["patient_profile"] = None

        def set_list_care_gaps(doc):
            doc["care_gaps_summary"] = []

        def set_null_provenance(doc):
            doc["vital_signs"][0]["provenance"] = None

        def set_int_verbatim_text(doc):
            doc["vital_signs"][0]["provenance"]["verbatim_text"] = 12345

        mutations = (
            ("null_patient_profile", set_null_profile),
            ("list_care_gaps_summary", set_list_care_gaps),
            ("null_provenance", set_null_provenance),
            ("int_verbatim_text", set_int_verbatim_text),
        )
        for case_name, mutator in mutations:
            with self.subTest(case=case_name):
                self.assertFalse(self._validate_chart1_mutation(mutator))

    def test_utf8_bom_json_passes_and_binary_pdf_or_missing_files_fail_cleanly(self):
        self.assertTrue(self._validate_temp_json(self.chart1_data, encoding="utf-8-sig"))

        pdf_result = self._run_cli(self.chart1_json, TEST_CHARTS_DIR / "chart_1_eleanor_vance.pdf")
        self.assertEqual(pdf_result.returncode, 1)
        self.assertNotIn("Traceback", pdf_result.stderr)
        self.assertIn("PDF", pdf_result.stderr)

        missing_result = self._run_cli(self.chart1_json, self._tmpdir / "nonexistent_chart.txt")
        self.assertEqual(missing_result.returncode, 1)
        self.assertNotIn("Traceback", missing_result.stderr)

    def test_cross_patient_context_isolation_rejected(self):
        def swap_patient(doc):
            doc["patient_profile"]["verbatim_name"] = "THORNE, MARCUS A."
            doc["patient_profile"]["date_of_birth"] = "1948-03-22"
            doc["patient_profile"]["verbatim_dob"] = "03/22/1948"

        self.assertFalse(self._validate_chart1_mutation(swap_patient))

    def test_nested_list_of_lists_and_missing_required_provenance_rejected(self):
        def add_nested_hallucination(doc):
            doc["extra_nested"] = [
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

        def remove_measure_provenance(doc):
            del doc["hedis_quality_measures"][0]["provenance"]

        self.assertFalse(self._validate_chart1_mutation(add_nested_hallucination))
        self.assertFalse(self._validate_chart1_mutation(remove_measure_provenance))

    def test_schema_enum_violation_rejected(self):
        def set_bad_enum(doc):
            doc["assessments_and_care_planning"]["depression_screening"][
                "score_interpretation"
            ] = "Minimal"

        self.assertFalse(self._validate_chart1_mutation(set_bad_enum))

    def test_non_finite_json_constants_rejected(self):
        for token in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(json_constant=token):
                raw = json.dumps(self.chart1_data).replace("100.0", token, 1)
                self.assertFalse(self._validate_temp_json(raw))

        for bad_float in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(api_float=bad_float):
                mutated = copy.deepcopy(self.chart1_data)
                mutated["extraction_metadata"]["provenance_accuracy_pct"] = bad_float
                errors = validator.validate_against_schema(mutated, _default_schema())
                self.assertTrue(errors, f"Expected schema error for {bad_float!r}")

    def test_cli_rejects_extra_unexpected_args(self):
        result = self._run_cli(self.chart1_json, self.chart1_txt, "unexpected_extra_arg")
        self.assertNotEqual(result.returncode, 0)

    def test_skill_md_example_json_conforms_to_schema(self):
        skill_text = load_text(BASE_DIR / "SKILL.md")
        match = re.search(r"```json\s*(\{.*?\})\s*```", skill_text, re.DOTALL)
        self.assertIsNotNone(match, "Could not find JSON example block in SKILL.md")
        example_data = json.loads(match.group(1))
        schema_errors = validator.validate_against_schema(example_data, _default_schema())
        self.assertEqual(schema_errors, [], "\n".join(schema_errors))
        care_gap_errors = validator._check_care_gaps(example_data)
        self.assertEqual(care_gap_errors, [], "\n".join(care_gap_errors))

    def test_unhashable_measure_status_fails_without_crash(self):
        for bad_status in (["CLOSED_MET"], {"value": "CLOSED_MET"}):
            with self.subTest(bad_status=bad_status):
                def set_bad_status(doc, value=bad_status):
                    doc["hedis_quality_measures"][0]["status"] = value

                self.assertFalse(self._validate_chart1_mutation(set_bad_status))

    def test_nul_byte_paths_and_deeply_nested_json_fail_cleanly(self):
        self.assertFalse(validator.validate_extraction("bad\x00.json", str(self.chart1_txt)))
        self.assertFalse(validator.validate_extraction(str(self.chart1_json), "bad\x00.txt"))
        self.assertFalse(
            validator.validate_extraction(
                str(self.chart1_json), str(self.chart1_txt), schema_path="bad\x00.json"
            )
        )

        depth = 1500
        deep_json = '{"a":' * depth + "1" + "}" * depth
        self.assertFalse(self._validate_temp_json(deep_json))

    def test_schema_validator_edge_cases_and_malformed_custom_schemas(self):
        # JSON Schema enum must not conflate Python bool and int (True == 1, False == 0).
        self.assertTrue(validator.validate_against_schema(True, {"enum": [0, 1]}))
        self.assertTrue(validator.validate_against_schema(1, {"enum": [True, False]}))
        self.assertEqual(validator.validate_against_schema(1, {"enum": [0, 1]}), [])

        # Pattern \d must match ASCII digits only (ECMA-262 / ISO parity).
        date_schema = {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"}
        for unicode_date in ("\u0662\u0660\u0662\u0666-\u0660\u0663-\u0663\u0660", "\uff12\uff10\uff12\uff16-\uff10\uff13-\uff13\uff10"):
            self.assertTrue(
                validator.validate_against_schema(unicode_date, date_schema),
                f"Expected ASCII digit enforcement for {unicode_date!r}",
            )

        # Even preceding backslashes before '$' still form an end-of-string anchor.
        backslash_schema = {"type": "string", "pattern": r"^abc\\$"}
        self.assertEqual(validator.validate_against_schema("abc\\", backslash_schema), [])
        self.assertTrue(validator.validate_against_schema("abc\\\n", backslash_schema))

        # Chained $ref resolves; cyclic $ref and malformed schema keywords fail closed.
        chained_schema = {
            "definitions": {
                "Target": {"type": "string", "minLength": 2},
                "Alias": {"$ref": "#/definitions/Target"},
            },
            "$ref": "#/definitions/Alias",
        }
        self.assertEqual(validator.validate_against_schema("ok", chained_schema), [])
        self.assertTrue(validator.validate_against_schema("x", chained_schema))

        cyclic_schema = {
            "definitions": {"Loop": {"$ref": "#/definitions/Loop"}},
            "$ref": "#/definitions/Loop",
        }
        self.assertTrue(validator.validate_against_schema("x", cyclic_schema))

        for bad_instance, bad_schema in (
            ("x", {"pattern": "[unclosed"}),
            ("x", {"enum": 123}),
            ("x", {"minLength": True}),
            (5, {"minimum": "0", "maximum": "10"}),
            ({"a": 1}, {"required": 123}),
        ):
            with self.subTest(bad_schema=bad_schema):
                self.assertTrue(validator.validate_against_schema(bad_instance, bad_schema))

    def test_patient_isolation_verbatim_dob_spoofing_and_empty_override_rejected(self):
        # Empty/whitespace explicit verbatim_dob must fail closed instead of falling back.
        for bad_v_dob in ("", "   "):
            with self.subTest(empty_verbatim_dob=bad_v_dob):
                def set_empty_vdob(doc, value=bad_v_dob):
                    doc["patient_profile"]["verbatim_dob"] = value

                self.assertFalse(self._validate_chart1_mutation(set_empty_vdob))

        # Spoofed verbatim_dob (chart text that does not match date_of_birth) must be rejected.
        def spoof_dob_mismatch(doc):
            doc["patient_profile"]["date_of_birth"] = "1948-03-22"
            doc["patient_profile"]["verbatim_dob"] = "11/14/1954"

        def spoof_dob_non_date(doc):
            doc["patient_profile"]["date_of_birth"] = "1999-01-01"
            doc["patient_profile"]["verbatim_dob"] = "Female"

        self.assertFalse(self._validate_chart1_mutation(spoof_dob_mismatch))
        self.assertFalse(self._validate_chart1_mutation(spoof_dob_non_date))

        # Valid alternate DOB formats match expected date (locale-independent).
        expected = date(1954, 11, 14)
        for valid_fmt in (
            "11/14/1954",
            "1954-11-14",
            "14/11/1954",
            "Nov 14, 1954",
            "Nov. 14, 1954",
            "Nov 14 1954",
            "Nov-14-1954",
            "14-Nov-1954",
            "14 Nov 1954",
            "1954-Nov-14",
            "1954 Nov 14",
        ):
            self.assertTrue(
                validator._verbatim_dob_matches_date(valid_fmt, expected),
                f"Expected valid DOB format to match: {valid_fmt!r}",
            )
        self.assertFalse(validator._verbatim_dob_matches_date("03/30/2026", expected))

        # Month-year strings, date ranges, and unseparated tokens must not bypass DOB matching.
        for bad_verbatim, target_date in (
            ("Mar 2024", date(1924, 3, 20)),
            ("Sep 2025", date(1925, 9, 20)),
            ("Mar 2026", date(1926, 3, 20)),
            ("May 1954", date(1954, 5, 19)),
            ("may 150", date(1950, 5, 1)),
            ("May1454", date(1954, 5, 14)),
            ("14May54", date(1954, 5, 14)),
            ("1954May14", date(1954, 5, 14)),
            ("Mar 10-15", date(1915, 3, 10)),
            ("Nov 14 - 16", date(1916, 11, 14)),
            ("14 Nov-16", date(1916, 11, 14)),
            ("1954 Nov-14", date(1954, 11, 14)),
        ):
            with self.subTest(bad_verbatim=bad_verbatim):
                self.assertFalse(validator._verbatim_dob_matches_date(bad_verbatim, target_date))

        # Month-year text present in chart_1 ("Mar 2024") must not pass patient isolation as a DOB.
        def spoof_month_year_dob(doc):
            doc["patient_profile"]["date_of_birth"] = "1924-03-20"
            doc["patient_profile"]["verbatim_dob"] = "Mar 2024"

        self.assertFalse(self._validate_chart1_mutation(spoof_month_year_dob))

        # Truncated numeric DOB slices of chart_1 dates ("11/14/1954", "03/30/2026") must fail.
        for forged_iso, sliced_dob in (
            ("1919-11-14", "11/14/19"),
            ("1954-01-14", "1/14/1954"),
            ("1919-01-14", "1/14/19"),
            ("1920-03-30", "03/30/20"),
        ):
            with self.subTest(sliced_numeric_dob=sliced_dob):
                def spoof_sliced_dob(doc, iso=forged_iso, vdob=sliced_dob):
                    doc["patient_profile"]["date_of_birth"] = iso
                    doc["patient_profile"]["verbatim_dob"] = vdob

                self.assertFalse(self._validate_chart1_mutation(spoof_sliced_dob))

        # Named-month and fallback DOB token boundaries reject partial slices while allowing punctuation.
        for chart_snippet, dob_iso, v_dob, expect_valid in (
            ("VANCE, ELEANOR V. DOB: Nov 14, 1954", "1919-11-14", "Nov 14, 19", False),
            ("VANCE, ELEANOR V. DOB: Nov 14, 1954", "1954-11-14", "Nov 14, 1954", True),
            ("VANCE, ELEANOR V. (14-Nov-1954).", "1954-11-04", "4-Nov-1954", False),
            ("VANCE, ELEANOR V. (14-Nov-1954).", "1919-11-04", "4-Nov-19", False),
            ("VANCE, ELEANOR V. (14-Nov-1954).", "1954-11-14", "14-Nov-1954", True),
            ("VANCE, ELEANOR V. DOB:1954-Nov-14", "1954-11-01", "1954-Nov-1", False),
            ("VANCE, ELEANOR V. DOB:1954-Nov-14", "1954-11-14", "1954-Nov-14", True),
            ("VANCE, ELEANOR V. Provider: Omar 14, 1954", "1954-03-14", "mar 14, 1954", False),
            ("VANCE, ELEANOR V. Ref 91954-11-140", "1954-11-14", None, False),
            ("VANCE, ELEANOR V. DOB:11/14/1954", "1954-11-14", None, True),
        ):
            with self.subTest(chart_snippet=chart_snippet, v_dob=v_dob):
                profile = {"verbatim_name": "VANCE, ELEANOR V.", "date_of_birth": dob_iso}
                if v_dob is not None:
                    profile["verbatim_dob"] = v_dob
                errors = validator._check_patient_isolation(
                    {"patient_profile": profile}, validator._SourceText(chart_snippet)
                )
                if expect_valid:
                    self.assertEqual(errors, [])
                else:
                    self.assertTrue(errors)

    def test_huge_json_integers_do_not_overflow_and_bounds_fail_closed(self):
        huge_int = 10**310

        # Bounded numeric/integer fields fail closed cleanly instead of raising OverflowError.
        for label, mutator in (
            (
                "provenance_accuracy_pct_over_max",
                lambda d: d["extraction_metadata"].__setitem__(
                    "provenance_accuracy_pct", huge_int
                ),
            ),
            (
                "provenance_accuracy_pct_under_min",
                lambda d: d["extraction_metadata"].__setitem__(
                    "provenance_accuracy_pct", -huge_int
                ),
            ),
            (
                "total_measures_evaluated_negative",
                lambda d: d["care_gaps_summary"].__setitem__(
                    "total_measures_evaluated", -huge_int
                ),
            ),
            (
                "total_measures_evaluated_huge",
                lambda d: d["care_gaps_summary"].__setitem__(
                    "total_measures_evaluated", huge_int
                ),
            ),
        ):
            with self.subTest(field=label):
                self.assertFalse(self._validate_chart1_mutation(mutator))

        # Unbounded integer/number fields accept finite JSON integers >= 10**309 without OverflowError.
        for label, mutator in (
            (
                "total_pages_huge",
                lambda d: d["document_metadata"].__setitem__("total_pages", huge_int),
            ),
            (
                "lab_result_value_huge",
                lambda d: d["laboratory_results"][0].__setitem__("result_value", huge_int),
            ),
        ):
            with self.subTest(unbounded_field=label):
                self.assertTrue(self._validate_chart1_mutation(mutator))

        # Custom schemas with >10^309 integer bounds and float bounds must not raise OverflowError.
        huge_bound_schema = {"type": "number", "minimum": -huge_int, "maximum": huge_int}
        self.assertEqual(validator.validate_against_schema(42, huge_bound_schema), [])
        self.assertEqual(validator.validate_against_schema(huge_int, huge_bound_schema), [])
        self.assertTrue(validator.validate_against_schema(huge_int + 1, huge_bound_schema))

        float_bound_schema = {"type": "number", "minimum": 0.0, "maximum": 100.0}
        self.assertTrue(validator.validate_against_schema(huge_int, float_bound_schema))
        self.assertTrue(validator.validate_against_schema(-huge_int, float_bound_schema))

    def test_audit_output_and_errors_sanitize_terminal_and_log_injection(self):
        mutated = copy.deepcopy(self.chart1_data)
        mutated["patient_profile"]["verbatim_name"] = "VANCE\x1b[31m\r\n[OK] FORGED\u202e"
        mutated["extra\x1b[32m\n  [PASS] ROOT: \"FAKE\""] = {
            "provenance": {
                "source_file": "chart_1_eleanor_vance.txt",
                "section_or_page": "Page 1",
                "verbatim_text": "BAD\x1b[31m\x9b2J\r\n  [PASS] FORGED\u2028\u2029\u202e — quote",
                "date_of_service": "2026-03-30",
            }
        }
        path = self._write_temp_json(mutated)
        result = self._run_cli(
            path, self.chart1_txt, env=_clean_subprocess_env(PYTHONIOENCODING="utf-8")
        )
        self.assertEqual(result.returncode, 1)

        for forbidden in ("\x1b", "\x9b", "\r", "\u2028", "\u2029", "\u202e"):
            self.assertNotIn(forbidden, result.stdout)
            self.assertNotIn(forbidden, result.stderr)

        for line in result.stdout.splitlines():
            self.assertFalse(
                line.lstrip().startswith("[PASS] FORGED"),
                f"Forged PASS line appeared in audit output: {line!r}",
            )
            self.assertFalse(
                line.lstrip().startswith('[PASS] ROOT: "FAKE"'),
                f"Forged key PASS line appeared in audit output: {line!r}",
            )
            self.assertFalse(
                line.lstrip().startswith("[OK] FORGED"),
                f"Forged OK line appeared in audit output: {line!r}",
            )

        # Escaped control tokens and printable Unicode em-dash are preserved in single-line output.
        self.assertIn("\\x1b[31m", result.stdout)
        self.assertIn("\\u202e", result.stdout)
        self.assertIn("— quote", result.stdout)

        # Missing file path errors on stderr also sanitize control characters onto a single line.
        bad_path_result = self._run_cli(
            self._tmpdir / "missing\x1b[31m\nFORGED.json", self.chart1_txt
        )
        self.assertEqual(bad_path_result.returncode, 1)
        for forbidden in ("\x1b", "\r"):
            self.assertNotIn(forbidden, bad_path_result.stderr)
        stderr_lines = bad_path_result.stderr.splitlines()
        self.assertEqual(len(stderr_lines), 1, msg=bad_path_result.stderr)
        self.assertIn("missing\\x1b[31m\\nFORGED.json':", stderr_lines[0])

        # Schema error paths also sanitize control sequences in $ref and required keys.
        schema_errors = validator.validate_against_schema(
            {"bad": 1},
            {
                "type": "object",
                "required": ["key\x1b[31m\nforged"],
                "properties": {"bad": {"$ref": "#/defs/miss\x1b[31m\u202e"}},
            },
        )
        self.assertEqual(len(schema_errors), 2, msg=schema_errors)
        for err in schema_errors:
            for forbidden in ("\x1b", "\n", "\u202e"):
                self.assertNotIn(forbidden, err)

    def test_schema_date_pattern_parity_for_optional_date_fields(self):
        mutations = (
            ("reconciliation_date", lambda d: d["medications_and_reconciliation"]["post_discharge_medication_reconciliation"].__setitem__("reconciliation_date", "03/30/2026")),
            ("discharge_date", lambda d: d["medications_and_reconciliation"]["post_discharge_medication_reconciliation"].__setitem__("discharge_date", "bad-date")),
            ("acp_date_of_service", lambda d: d["assessments_and_care_planning"]["advance_care_planning"].__setitem__("date_of_service", "03/30/2026")),
            ("fsa_date_of_service", lambda d: d["assessments_and_care_planning"]["functional_status_assessment"].__setitem__("date_of_service", "2026/03/30")),
            ("pain_date_of_service", lambda d: d["assessments_and_care_planning"]["pain_assessment"].__setitem__("date_of_service", "")),
            ("empty_verbatim_dob", lambda d: d["patient_profile"].__setitem__("verbatim_dob", "")),
        )
        for label, mutator in mutations:
            with self.subTest(field=label):
                doc = copy.deepcopy(self.chart1_data)
                mutator(doc)
                errors = validator.validate_against_schema(doc, _default_schema())
                self.assertTrue(errors, f"Expected schema error for {label}")

    def test_audit_report_accuracy_counts_invalid_or_empty_provenance(self):
        mutated = copy.deepcopy(self.chart1_data)
        mutated["vital_signs"][0]["provenance"]["verbatim_text"] = "   "
        path = self._write_temp_json(mutated)
        result = self._run_cli(
            path, self.chart1_txt, env=_clean_subprocess_env(PYTHONIOENCODING="utf-8")
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("Total Verbatim Quotes Checked: 24", result.stdout)
        self.assertNotIn("Provenance Accuracy:          100.0%", result.stdout)

        only_bad_prov = {
            "patient_profile": self.chart1_data["patient_profile"],
            "clinical_encounters": [{"provenance": {"verbatim_text": ""}}],
        }
        bad_path = self._write_temp_json(only_bad_prov)
        bad_result = self._run_cli(bad_path, self.chart1_txt)
        self.assertEqual(bad_result.returncode, 1)
        self.assertNotIn("No provenance entries found to verify", bad_result.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
