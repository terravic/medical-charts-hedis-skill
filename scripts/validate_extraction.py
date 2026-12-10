#!/usr/bin/env python3
"""
HEDIS Quality Extraction & Referential Integrity Validator

Checks:
1. Schema conformity against hedis_extraction_schema.json (stdlib-only Draft-07 subset).
2. Referential integrity: every provenance.verbatim_text must exist in the source chart.
3. Strict ISO date validation (YYYY-MM-DD) and single-patient context isolation.
4. Care gap mathematical accounting and measure-list reconciliation.
"""

import argparse
from datetime import date
import json
import os
import re
import sys

DEFAULT_SCHEMA_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "schemas",
    "hedis_extraction_schema.json",
)

_ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_DATE_FIELDS = ("date_of_service", "reconciliation_date", "discharge_date")


def _safe_print(text, stream=None):
    """Write text safely regardless of console encoding (e.g. cp1252 or ASCII)."""
    target = sys.stdout if stream is None else stream
    encoding = getattr(target, "encoding", None) or "utf-8"
    safe = text.encode(encoding, errors="replace").decode(encoding, errors="replace")
    print(safe, file=target)


def is_valid_iso_date(value):
    """Return True iff value is a valid calendar YYYY-MM-DD string with no extra whitespace."""
    if not isinstance(value, str) or not _ISO_DATE_RE.fullmatch(value):
        return False
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def _is_strict_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _is_strict_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _resolve_ref(ref, root_schema):
    if not isinstance(ref, str) or not ref.startswith("#/"):
        return None
    node = root_schema
    for part in ref[2:].split("/"):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node if isinstance(node, dict) else None


def _matches_type(value, expected_type):
    if expected_type == "object":
        return isinstance(value, dict)
    if expected_type == "array":
        return isinstance(value, list)
    if expected_type == "string":
        return isinstance(value, str)
    if expected_type == "integer":
        return _is_strict_int(value)
    if expected_type == "number":
        return _is_strict_number(value)
    if expected_type == "boolean":
        return isinstance(value, bool)
    if expected_type == "null":
        return value is None
    return False


def validate_against_schema(instance, schema, root_schema=None, path="ROOT"):
    """Validate a JSON value against a Draft-07 schema dict and return error strings."""
    root = schema if root_schema is None else root_schema
    errors = []

    if not isinstance(schema, dict):
        return [f"[{path}] Invalid schema definition (expected object)"]

    if "$ref" in schema:
        resolved = _resolve_ref(schema["$ref"], root)
        if resolved is None:
            return [f"[{path}] Unresolvable schema $ref: '{schema['$ref']}'"]
        schema = resolved

    expected_type = schema.get("type")
    if expected_type is not None:
        allowed = expected_type if isinstance(expected_type, list) else [expected_type]
        if not any(_matches_type(instance, t) for t in allowed):
            errors.append(
                f"[{path}] Schema type mismatch: expected {expected_type}, "
                f"got {type(instance).__name__}"
            )
            return errors

    if "enum" in schema and instance not in schema["enum"]:
        errors.append(
            f"[{path}] Schema enum violation: {instance!r} not in {schema['enum']}"
        )

    if isinstance(instance, str):
        min_length = schema.get("minLength")
        if isinstance(min_length, int) and len(instance) < min_length:
            errors.append(
                f"[{path}] Schema minLength violation: length {len(instance)} < {min_length}"
            )
        pattern = schema.get("pattern")
        if isinstance(pattern, str):
            # Replace trailing '$' with '\Z' so Python regex never accepts trailing newlines.
            anchored = pattern[:-1] + r"\Z" if pattern.endswith("$") and not pattern.endswith(r"\$") else pattern
            if re.search(anchored, instance) is None:
                errors.append(
                    f"[{path}] Schema pattern violation: {instance!r} does not match {pattern!r}"
                )

    if _is_strict_number(instance):
        minimum = schema.get("minimum")
        if minimum is not None and instance < minimum:
            errors.append(f"[{path}] Schema minimum violation: {instance} < {minimum}")
        maximum = schema.get("maximum")
        if maximum is not None and instance > maximum:
            errors.append(f"[{path}] Schema maximum violation: {instance} > {maximum}")

    if isinstance(instance, dict):
        for req_key in schema.get("required", []):
            if req_key not in instance:
                errors.append(f"[{path}] Missing required schema property: '{req_key}'")
        properties = schema.get("properties", {})
        if isinstance(properties, dict):
            for key, prop_schema in properties.items():
                if key in instance:
                    errors.extend(
                        validate_against_schema(
                            instance[key], prop_schema, root, f"{path}.{key}"
                        )
                    )

    elif isinstance(instance, list):
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for idx, item in enumerate(instance):
                errors.extend(
                    validate_against_schema(item, item_schema, root, f"{path}[{idx}]")
                )

    return errors


def _load_json_file(path, label):
    if not isinstance(path, (str, os.PathLike)) or not str(path).strip():
        _safe_print(f"ERROR: Invalid {label} path: must be a non-empty file path.", stream=sys.stderr)
        return None
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            payload = json.load(f)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        _safe_print(f"ERROR: Failed to load {label} '{path}': {exc}", stream=sys.stderr)
        return None
    if not isinstance(payload, dict):
        _safe_print(
            f"ERROR: Root of {label} '{path}' must be a JSON object, got {type(payload).__name__}.",
            stream=sys.stderr,
        )
        return None
    return payload


def _load_source_text(source_chart_path):
    if not isinstance(source_chart_path, (str, os.PathLike)) or not str(source_chart_path).strip():
        _safe_print("ERROR: Invalid source_chart_path: must be a non-empty file path.", stream=sys.stderr)
        return None
    path_str = str(source_chart_path)
    if path_str.lower().endswith(".pdf"):
        _safe_print(
            f"ERROR: Source chart '{source_chart_path}' is a binary PDF file. "
            "Extract UTF-8 text first (e.g., via pdftotext or a .txt chart) before validating.",
            stream=sys.stderr,
        )
        return None
    try:
        with open(source_chart_path, "r", encoding="utf-8-sig") as f:
            source_text = f.read()
    except (OSError, UnicodeDecodeError) as exc:
        _safe_print(
            f"ERROR: Failed to read UTF-8 source chart text '{source_chart_path}': {exc}",
            stream=sys.stderr,
        )
        return None
    if source_text.startswith("%PDF-"):
        _safe_print(
            f"ERROR: Source chart '{source_chart_path}' contains binary PDF data. "
            "Provide extracted UTF-8 text instead.",
            stream=sys.stderr,
        )
        return None
    return source_text


def _check_patient_isolation(data, source_text, norm_source, errors):
    prof = data.get("patient_profile")
    if not isinstance(prof, dict):
        errors.append("patient_profile must be a JSON object")
        return

    name = prof.get("verbatim_name")
    if not isinstance(name, str) or not " ".join(name.split()):
        errors.append("Missing or empty patient_profile.verbatim_name")
    else:
        norm_name = " ".join(name.split())
        if name not in source_text and norm_name not in norm_source:
            errors.append(
                f"Context Isolation Violation: patient_profile.verbatim_name '{name}' "
                "not found in source document"
            )

    dob = prof.get("date_of_birth")
    if not is_valid_iso_date(dob):
        errors.append(
            f"Invalid patient_profile.date_of_birth: {dob!r} (must be valid calendar YYYY-MM-DD)"
        )
        return

    verbatim_dob = prof.get("verbatim_dob")
    if isinstance(verbatim_dob, str) and " ".join(verbatim_dob.split()):
        norm_vdob = " ".join(verbatim_dob.split())
        if verbatim_dob not in source_text and norm_vdob not in norm_source:
            errors.append(
                f"Context Isolation Violation: patient_profile.verbatim_dob '{verbatim_dob}' "
                "not found in source document"
            )
    else:
        parsed = date.fromisoformat(dob)
        us_dob = f"{parsed.month:02d}/{parsed.day:02d}/{parsed.year:04d}"
        if dob not in norm_source and us_dob not in norm_source:
            errors.append(
                f"Context Isolation Violation: patient_profile.date_of_birth '{dob}' "
                "not found in source document"
            )


def _check_care_gaps(data, errors):
    cg = data.get("care_gaps_summary")
    if not isinstance(cg, dict):
        errors.append("care_gaps_summary must be a JSON object")
        return

    required_counts = (
        "total_measures_evaluated",
        "closed_gaps_count",
        "open_gaps_count",
        "excluded_count",
    )
    counts = {}
    for field in required_counts:
        val = cg.get(field)
        if not _is_strict_int(val) or val < 0:
            errors.append(
                f"care_gaps_summary.{field} must be a non-negative integer, got {val!r}"
            )
            return
        counts[field] = val

    not_applicable = cg.get("not_applicable_count", 0)
    if not _is_strict_int(not_applicable) or not_applicable < 0:
        errors.append(
            f"care_gaps_summary.not_applicable_count must be a non-negative integer, "
            f"got {not_applicable!r}"
        )
        return

    expected_total = (
        counts["closed_gaps_count"]
        + counts["open_gaps_count"]
        + counts["excluded_count"]
        + not_applicable
    )
    if counts["total_measures_evaluated"] != expected_total:
        errors.append(
            f"Care Gap counts mismatch: total ({counts['total_measures_evaluated']}) != "
            f"closed ({counts['closed_gaps_count']}) + open ({counts['open_gaps_count']}) + "
            f"excluded ({counts['excluded_count']})"
            + (f" + not_applicable ({not_applicable})" if not_applicable else "")
        )

    open_items = cg.get("open_action_items")
    if not isinstance(open_items, list):
        errors.append("care_gaps_summary.open_action_items must be a JSON array")
    elif len(open_items) != counts["open_gaps_count"]:
        errors.append(
            f"Care Gap action items mismatch: open_action_items ({len(open_items)}) != "
            f"open_gaps_count ({counts['open_gaps_count']})"
        )

    measures = data.get("hedis_quality_measures")
    if isinstance(measures, list):
        status_counts = {"CLOSED_MET": 0, "OPEN_GAP": 0, "EXCLUDED": 0, "NOT_APPLICABLE": 0}
        for measure in measures:
            if isinstance(measure, dict) and measure.get("status") in status_counts:
                status_counts[measure["status"]] += 1

        if counts["total_measures_evaluated"] != len(measures):
            errors.append(
                f"Care Gap measure count mismatch: total_measures_evaluated "
                f"({counts['total_measures_evaluated']}) != len(hedis_quality_measures) ({len(measures)})"
            )
        if counts["closed_gaps_count"] != status_counts["CLOSED_MET"]:
            errors.append(
                f"Care Gap closed count mismatch: closed_gaps_count ({counts['closed_gaps_count']}) "
                f"!= CLOSED_MET measures ({status_counts['CLOSED_MET']})"
            )
        if counts["open_gaps_count"] != status_counts["OPEN_GAP"]:
            errors.append(
                f"Care Gap open count mismatch: open_gaps_count ({counts['open_gaps_count']}) "
                f"!= OPEN_GAP measures ({status_counts['OPEN_GAP']})"
            )
        if counts["excluded_count"] != status_counts["EXCLUDED"]:
            errors.append(
                f"Care Gap excluded count mismatch: excluded_count ({counts['excluded_count']}) "
                f"!= EXCLUDED measures ({status_counts['EXCLUDED']})"
            )
        if not_applicable != status_counts["NOT_APPLICABLE"]:
            errors.append(
                f"Care Gap not_applicable count mismatch: not_applicable_count ({not_applicable}) "
                f"!= NOT_APPLICABLE measures ({status_counts['NOT_APPLICABLE']})"
            )


def validate_extraction(json_path, source_chart_path, schema_path=None):
    resolved_schema = DEFAULT_SCHEMA_PATH if schema_path is None else schema_path
    schema = _load_json_file(resolved_schema, "schema")
    if schema is None:
        return False

    data = _load_json_file(json_path, "extraction JSON")
    if data is None:
        return False

    source_text = _load_source_text(source_chart_path)
    if source_text is None:
        return False

    norm_source = " ".join(source_text.split())

    _safe_print("=" * 80)
    _safe_print(f"VALIDATING EXTRACTION: {os.path.basename(str(json_path))}")
    _safe_print(f"SOURCE DOCUMENT:       {os.path.basename(str(source_chart_path))}")
    _safe_print("=" * 80)

    errors = validate_against_schema(data, schema)
    warnings = []
    verbatim_checks = []

    def walk(obj, context_name):
        if isinstance(obj, dict):
            for date_key in _DATE_FIELDS:
                if date_key in obj and not is_valid_iso_date(obj[date_key]):
                    errors.append(
                        f"[{context_name}.{date_key}] Invalid ISO date: {obj[date_key]!r} "
                        "(must be valid calendar YYYY-MM-DD)"
                    )

            if "provenance" in obj:
                prov = obj["provenance"]
                if not isinstance(prov, dict):
                    errors.append(
                        f"[{context_name}] provenance must be a JSON object, "
                        f"got {type(prov).__name__}"
                    )
                else:
                    for req_text_key in ("source_file", "section_or_page"):
                        val = prov.get(req_text_key)
                        if not isinstance(val, str) or not " ".join(val.split()):
                            errors.append(
                                f"[{context_name}] Missing or whitespace-only "
                                f"{req_text_key} in provenance"
                            )

                    dos = prov.get("date_of_service")
                    if not is_valid_iso_date(dos):
                        errors.append(
                            f"[{context_name}] Invalid date_of_service: {dos!r} "
                            "(must be valid calendar YYYY-MM-DD)"
                        )

                    verb = prov.get("verbatim_text")
                    norm_verb = " ".join(verb.split()) if isinstance(verb, str) else ""
                    if not norm_verb:
                        errors.append(
                            f"[{context_name}] Missing or whitespace-only verbatim_text in provenance"
                        )
                    else:
                        snippet = verb[:60] + ("..." if len(verb) > 60 else "")
                        if verb in source_text or norm_verb in norm_source:
                            verbatim_checks.append((context_name, True, snippet))
                        else:
                            errors.append(
                                f"[{context_name}] Referential Integrity Violation! "
                                f'verbatim_text not found in source: "{verb}"'
                            )
                            verbatim_checks.append((context_name, False, snippet))

            for key, val in obj.items():
                if key == "provenance":
                    continue
                walk(val, f"{context_name}.{key}")

        elif isinstance(obj, list):
            for idx, item in enumerate(obj):
                walk(item, f"{context_name}[{idx}]")

    # 1. Patient Profile & Context Isolation
    _check_patient_isolation(data, source_text, norm_source, errors)

    # 2. Document metadata dates
    doc_meta = data.get("document_metadata")
    if isinstance(doc_meta, dict) and isinstance(doc_meta.get("dates_of_service_found"), list):
        for idx, d in enumerate(doc_meta["dates_of_service_found"]):
            if not is_valid_iso_date(d):
                errors.append(
                    f"[ROOT.document_metadata.dates_of_service_found[{idx}]] "
                    f"Invalid ISO date: {d!r} (must be valid calendar YYYY-MM-DD)"
                )

    # 3. Recursive Provenance & Date Checks
    walk(data, "ROOT")
    if not verbatim_checks:
        errors.append("No provenance entries found to verify")

    # 4. Care Gap Math & Measure Reconciliation
    _check_care_gaps(data, errors)

    # Output Summary
    _safe_print(f"\nPROVENANCE VERIFICATION RESULTS ({len(verbatim_checks)} verified snippets):")
    passed_snippets = sum(1 for _, ok, _ in verbatim_checks if ok)
    for ctx, ok, snip in verbatim_checks:
        status_label = "PASS" if ok else "FAIL"
        _safe_print(f'  [{status_label}] {ctx}: "{snip}"')

    accuracy = (passed_snippets / len(verbatim_checks) * 100.0) if verbatim_checks else 0.0
    _safe_print("\nSUMMARY AUDIT REPORT:")
    _safe_print(f"  - Total Verbatim Quotes Checked: {len(verbatim_checks)}")
    _safe_print(f"  - Provenance Accuracy:          {accuracy:.1f}%")
    _safe_print(f"  - Total Validation Errors:      {len(errors)}")
    _safe_print(f"  - Total Validation Warnings:    {len(warnings)}")

    if warnings:
        _safe_print("\nWARNINGS:")
        for w in warnings:
            _safe_print(f"  [WARN] {w}")

    if errors:
        _safe_print("\nERRORS FOUND:")
        for e in errors:
            _safe_print(f"  [ERROR] {e}")
        return False

    _safe_print("\n[OK] ALL REFERENTIAL INTEGRITY AND SCHEMA CHECKS PASSED WITH 100% FIDELITY.")
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Validate HEDIS extraction JSON against schema and source chart text."
    )
    parser.add_argument("extraction_json", help="Path to extracted HEDIS JSON file")
    parser.add_argument("source_chart", help="Path to UTF-8 source chart text file")
    parser.add_argument(
        "--schema",
        default=None,
        help="Optional path to JSON schema (defaults to schemas/hedis_extraction_schema.json)",
    )
    args = parser.parse_args(argv)
    ok = validate_extraction(args.extraction_json, args.source_chart, schema_path=args.schema)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
