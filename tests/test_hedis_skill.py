#!/usr/bin/env python3
"""
Unit and Integration Test Suite for Clinical Chart HEDIS/QRS Extraction Skill.

Runs automated verification on:
1. Referential Integrity: Every verbatim_text exists exactly in source chart documents.
2. Structure & ISO Date Formats: Schema conformance without external dependencies.
3. Care Gap Math: Accounting consistency across total, closed, open, and excluded measures.
4. Clinical Quality Logic: Domain-specific verification (Diabetes, CVD, Screenings, Older Adults).
"""

import os
import sys
import json
import re
import unittest
from pathlib import Path

# Paths
BASE_DIR = Path(__file__).resolve().parent.parent
TEST_CHARTS_DIR = BASE_DIR / "test_charts"
SCHEMAS_DIR = BASE_DIR / "schemas"


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_text(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def collect_verbatim_provenances(obj, path="ROOT"):
    """Recursively collect all provenance objects from extracted JSON."""
    provenances = []
    if isinstance(obj, dict):
        if "provenance" in obj and isinstance(obj["provenance"], dict):
            provenances.append((path, obj["provenance"]))
        for k, v in obj.items():
            provenances.extend(collect_verbatim_provenances(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            provenances.extend(collect_verbatim_provenances(item, f"{path}[{idx}]"))
    return provenances


class BaseExtractionTestCase(unittest.TestCase):
    """Base test case providing shared assertions for chart extraction audits."""

    ISO_DATE_REGEX = re.compile(r"^\d{4}-\d{2}-\d{2}$")
    VALID_STATUSES = {"CLOSED_MET", "OPEN_GAP", "EXCLUDED", "NOT_APPLICABLE"}

    def assert_referential_integrity(self, extraction_data, source_text):
        """Assert that all verbatim quotes exist character-for-character in source."""
        provenances = collect_verbatim_provenances(extraction_data)
        self.assertGreater(len(provenances), 0, "No provenance entries found to verify.")

        norm_source = " ".join(source_text.split())
        failures = []

        for ctx, prov in provenances:
            verbatim = prov.get("verbatim_text", "")
            self.assertTrue(verbatim, f"Empty verbatim_text found at {ctx}")

            norm_verb = " ".join(verbatim.split())
            if verbatim not in source_text and norm_verb not in norm_source:
                failures.append(f"[{ctx}] Quote not found in source text: '{verbatim}'")

        self.assertEqual(
            len(failures), 0,
            f"Referential integrity violations ({len(failures)}):\n" + "\n".join(failures)
        )

    def assert_date_formats(self, extraction_data):
        """Assert all date_of_service and date_of_birth match YYYY-MM-DD."""
        provenances = collect_verbatim_provenances(extraction_data)
        for ctx, prov in provenances:
            dos = prov.get("date_of_service", "")
            self.assertTrue(
                self.ISO_DATE_REGEX.match(dos),
                f"[{ctx}] Invalid date_of_service format '{dos}', must be YYYY-MM-DD"
            )

        dob = extraction_data.get("patient_profile", {}).get("date_of_birth", "")
        self.assertTrue(
            self.ISO_DATE_REGEX.match(dob),
            f"Invalid patient date_of_birth format '{dob}', must be YYYY-MM-DD"
        )

    def assert_care_gap_math(self, extraction_data):
        """Assert total_measures_evaluated == closed + open + excluded."""
        cg = extraction_data.get("care_gaps_summary", {})
        total = cg.get("total_measures_evaluated", 0)
        closed = cg.get("closed_gaps_count", 0)
        opened = cg.get("open_gaps_count", 0)
        excluded = cg.get("excluded_count", 0)

        self.assertEqual(
            total, closed + opened + excluded,
            f"Care gap math mismatch: total ({total}) != closed ({closed}) + open ({opened}) + excluded ({excluded})"
        )

        open_action_items = cg.get("open_action_items", [])
        self.assertEqual(
            len(open_action_items), opened,
            f"open_action_items count ({len(open_action_items)}) does not match open_gaps_count ({opened})"
        )

    def assert_schema_core_sections(self, extraction_data):
        """Assert required root sections exist."""
        required_keys = [
            "patient_profile", "document_metadata", "vital_signs",
            "laboratory_results", "hedis_quality_measures",
            "care_gaps_summary", "extraction_metadata"
        ]
        for key in required_keys:
            self.assertIn(key, extraction_data, f"Missing required root section: '{key}'")

        # Patient Profile assertions
        profile = extraction_data["patient_profile"]
        self.assertIn("verbatim_name", profile)
        self.assertIn("date_of_birth", profile)
        self.assertIn("gender", profile)
        self.assertIn("identifiers", profile)

        # Measure Status assertions
        for measure in extraction_data.get("hedis_quality_measures", []):
            self.assertIn("measure_id", measure)
            self.assertIn("status", measure)
            self.assertIn(
                measure["status"], self.VALID_STATUSES,
                f"Invalid measure status '{measure['status']}' in measure {measure.get('measure_id')}"
            )


class TestChart1EleanorVance(BaseExtractionTestCase):
    """Tests for Chart 1: Eleanor Vance (Diabetes, Hypertension, Preventive)."""

    def setUp(self):
        self.json_data = load_json(TEST_CHARTS_DIR / "chart_1_extraction.json")
        self.chart_text = load_text(TEST_CHARTS_DIR / "chart_1_eleanor_vance.txt")

    def test_schema_and_dates(self):
        self.assert_schema_core_sections(self.json_data)
        self.assert_date_formats(self.json_data)

    def test_referential_integrity(self):
        self.assert_referential_integrity(self.json_data, self.chart_text)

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

    def test_schema_and_dates(self):
        self.assert_schema_core_sections(self.json_data)
        self.assert_date_formats(self.json_data)

    def test_referential_integrity(self):
        self.assert_referential_integrity(self.json_data, self.chart_text)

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

    def test_schema_and_dates(self):
        self.assert_schema_core_sections(self.json_data)
        self.assert_date_formats(self.json_data)

    def test_referential_integrity(self):
        self.assert_referential_integrity(self.json_data, self.chart_text)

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
