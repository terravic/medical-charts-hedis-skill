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
from collections import Counter
from datetime import date
import json
import math
import os
import re
import sys

DEFAULT_SCHEMA_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "schemas",
    "hedis_extraction_schema.json",
)

_ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_ISO_DATE_HINT = "(must be valid calendar YYYY-MM-DD)"
_DATE_FIELDS = ("date_of_service", "reconciliation_date", "discharge_date")
_PROVENANCE_TEXT_FIELDS = ("source_file", "section_or_page")
_SNIPPET_MAX_LEN = 60
_CARE_GAP_COUNT_SPECS = (
    ("total_measures_evaluated", None),
    ("closed_gaps_count", None),
    ("open_gaps_count", None),
    ("excluded_count", None),
    ("not_applicable_count", 0),
)
_CARE_GAP_STATUS_FIELDS = (
    ("closed_gaps_count", "CLOSED_MET", "closed"),
    ("open_gaps_count", "OPEN_GAP", "open"),
    ("excluded_count", "EXCLUDED", "excluded"),
    ("not_applicable_count", "NOT_APPLICABLE", "not_applicable"),
)


class _SourceText:
    """Exact-first source matcher that normalizes whitespace lazily on first miss."""

    def __init__(self, raw):
        self.raw = raw
        self._normalized = None

    def contains(self, snippet):
        if snippet in self.raw:
            return True
        if self._normalized is None:
            self._normalized = " ".join(self.raw.split())
        return " ".join(snippet.split()) in self._normalized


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
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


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


def _anchor_pattern(pattern):
    # Replace trailing '$' with '\Z' so Python regex never accepts trailing newlines.
    if pattern.endswith("$") and not pattern.endswith(r"\$"):
        return pattern[:-1] + r"\Z"
    return pattern


def _validate_node(instance, schema, root, path, errors):
    if not isinstance(schema, dict):
        errors.append(f"[{path}] Invalid schema definition (expected object)")
        return

    if "$ref" in schema:
        resolved = _resolve_ref(schema["$ref"], root)
        if resolved is None:
            errors.append(f"[{path}] Unresolvable schema $ref: '{schema['$ref']}'")
            return
        schema = resolved

    expected_type = schema.get("type")
    if expected_type is not None:
        allowed = expected_type if isinstance(expected_type, list) else [expected_type]
        if not any(_matches_type(instance, t) for t in allowed):
            errors.append(
                f"[{path}] Schema type mismatch: expected {expected_type}, "
                f"got {type(instance).__name__}"
            )
            return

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
        if isinstance(pattern, str) and re.search(_anchor_pattern(pattern), instance) is None:
            errors.append(
                f"[{path}] Schema pattern violation: {instance!r} does not match {pattern!r}"
            )
    elif _is_strict_number(instance):
        minimum = schema.get("minimum")
        if minimum is not None and instance < minimum:
            errors.append(f"[{path}] Schema minimum violation: {instance} < {minimum}")
        maximum = schema.get("maximum")
        if maximum is not None and instance > maximum:
            errors.append(f"[{path}] Schema maximum violation: {instance} > {maximum}")
    elif isinstance(instance, dict):
        for req_key in schema.get("required", []):
            if req_key not in instance:
                errors.append(f"[{path}] Missing required schema property: '{req_key}'")
        properties = schema.get("properties")
        if not isinstance(properties, dict):
            return
        for key, prop_schema in properties.items():
            if key not in instance:
                continue
            _validate_node(instance[key], prop_schema, root, f"{path}.{key}", errors)
    elif isinstance(instance, list):
        item_schema = schema.get("items")
        if not isinstance(item_schema, dict):
            return
        for idx, item in enumerate(instance):
            _validate_node(item, item_schema, root, f"{path}[{idx}]", errors)


def validate_against_schema(instance, schema, root_schema=None, path="ROOT"):
    """Validate a JSON value against a Draft-07 schema dict and return error strings."""
    root = schema if root_schema is None else root_schema
    errors = []
    _validate_node(instance, schema, root, path, errors)
    return errors


def _validate_file_path(path, label):
    if not isinstance(path, (str, os.PathLike)) or not str(path).strip():
        _safe_print(f"ERROR: Invalid {label}: must be a non-empty file path.", stream=sys.stderr)
        return False
    return True


def _reject_json_constant(token):
    raise json.JSONDecodeError(f"Non-standard JSON constant {token!r} is not allowed", token, 0)


def _load_json_file(path, label):
    if not _validate_file_path(path, f"{label} path"):
        return None
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            payload = json.load(f, parse_constant=_reject_json_constant)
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
    if not _validate_file_path(source_chart_path, "source_chart_path"):
        return None
    if str(source_chart_path).lower().endswith(".pdf"):
        _safe_print(
            f"ERROR: Source chart '{source_chart_path}' is a binary PDF file. "
            "Extract UTF-8 text first (e.g., via pdftotext or a .txt chart) before validating.",
            stream=sys.stderr,
        )
        return None
    try:
        with open(source_chart_path, "rb") as f:
            head = f.read(8)
            if head.startswith((b"%PDF-", b"\xef\xbb\xbf%PDF-")):
                _safe_print(
                    f"ERROR: Source chart '{source_chart_path}' contains binary PDF data. "
                    "Provide extracted UTF-8 text instead.",
                    stream=sys.stderr,
                )
                return None
            raw_bytes = head + f.read()
        source_text = raw_bytes.decode("utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        _safe_print(
            f"ERROR: Failed to read UTF-8 source chart text '{source_chart_path}': {exc}",
            stream=sys.stderr,
        )
        return None
    if "\r" in source_text:
        source_text = source_text.replace("\r\n", "\n").replace("\r", "\n")
    return source_text


def _check_patient_isolation(extraction, source):
    errors = []
    profile = extraction.get("patient_profile")
    if not isinstance(profile, dict):
        return ["patient_profile must be a JSON object"]

    name = profile.get("verbatim_name")
    if not isinstance(name, str) or not name.strip():
        errors.append("Missing or empty patient_profile.verbatim_name")
    elif not source.contains(name):
        errors.append(
            f"Context Isolation Violation: patient_profile.verbatim_name '{name}' "
            "not found in source document"
        )

    dob = profile.get("date_of_birth")
    if not is_valid_iso_date(dob):
        errors.append(f"Invalid patient_profile.date_of_birth: {dob!r} {_ISO_DATE_HINT}")
        return errors

    verbatim_dob = profile.get("verbatim_dob")
    if isinstance(verbatim_dob, str) and verbatim_dob.strip():
        if not source.contains(verbatim_dob):
            errors.append(
                f"Context Isolation Violation: patient_profile.verbatim_dob '{verbatim_dob}' "
                "not found in source document"
            )
    else:
        parsed = date.fromisoformat(dob)
        us_dob = f"{parsed.month:02d}/{parsed.day:02d}/{parsed.year:04d}"
        if dob not in source.raw and us_dob not in source.raw:
            errors.append(
                f"Context Isolation Violation: patient_profile.date_of_birth '{dob}' "
                "not found in source document"
            )

    return errors


def _check_document_metadata_dates(extraction):
    doc_meta = extraction.get("document_metadata")
    if not isinstance(doc_meta, dict):
        return []
    dates_found = doc_meta.get("dates_of_service_found")
    if not isinstance(dates_found, list):
        return []
    return [
        f"[ROOT.document_metadata.dates_of_service_found[{idx}]] "
        f"Invalid ISO date: {value!r} {_ISO_DATE_HINT}"
        for idx, value in enumerate(dates_found)
        if not is_valid_iso_date(value)
    ]


def _check_care_gaps(extraction):
    summary = extraction.get("care_gaps_summary")
    if not isinstance(summary, dict):
        return ["care_gaps_summary must be a JSON object"]

    errors = []
    counts = {}
    for field, default in _CARE_GAP_COUNT_SPECS:
        val = summary.get(field, default)
        if not _is_strict_int(val) or val < 0:
            errors.append(
                f"care_gaps_summary.{field} must be a non-negative integer, got {val!r}"
            )
            return errors
        counts[field] = val

    not_applicable = counts["not_applicable_count"]
    expected_total = sum(counts[field] for field, _, _ in _CARE_GAP_STATUS_FIELDS)
    if counts["total_measures_evaluated"] != expected_total:
        na_suffix = f" + not_applicable ({not_applicable})" if not_applicable else ""
        errors.append(
            f"Care Gap counts mismatch: total ({counts['total_measures_evaluated']}) != "
            f"closed ({counts['closed_gaps_count']}) + open ({counts['open_gaps_count']}) + "
            f"excluded ({counts['excluded_count']}){na_suffix}"
        )

    open_items = summary.get("open_action_items")
    if not isinstance(open_items, list):
        errors.append("care_gaps_summary.open_action_items must be a JSON array")
    elif len(open_items) != counts["open_gaps_count"]:
        errors.append(
            f"Care Gap action items mismatch: open_action_items ({len(open_items)}) != "
            f"open_gaps_count ({counts['open_gaps_count']})"
        )

    measures = extraction.get("hedis_quality_measures")
    if not isinstance(measures, list):
        return errors

    status_counts = Counter(
        measure.get("status") for measure in measures if isinstance(measure, dict)
    )
    if counts["total_measures_evaluated"] != len(measures):
        errors.append(
            f"Care Gap measure count mismatch: total_measures_evaluated "
            f"({counts['total_measures_evaluated']}) != len(hedis_quality_measures) ({len(measures)})"
        )
    for field, status, label in _CARE_GAP_STATUS_FIELDS:
        if counts[field] != status_counts[status]:
            errors.append(
                f"Care Gap {label} count mismatch: {field} ({counts[field]}) "
                f"!= {status} measures ({status_counts[status]})"
            )
    return errors


def _validate_provenance_entry(prov, context_name, source, errors, verbatim_checks):
    if not isinstance(prov, dict):
        errors.append(
            f"[{context_name}] provenance must be a JSON object, got {type(prov).__name__}"
        )
        return

    for req_text_key in _PROVENANCE_TEXT_FIELDS:
        val = prov.get(req_text_key)
        if not isinstance(val, str) or not val.strip():
            errors.append(
                f"[{context_name}] Missing or whitespace-only {req_text_key} in provenance"
            )

    date_of_service = prov.get("date_of_service")
    if not is_valid_iso_date(date_of_service):
        errors.append(
            f"[{context_name}] Invalid date_of_service: {date_of_service!r} {_ISO_DATE_HINT}"
        )

    verbatim_text = prov.get("verbatim_text")
    if not isinstance(verbatim_text, str) or not verbatim_text.strip():
        errors.append(f"[{context_name}] Missing or whitespace-only verbatim_text in provenance")
        return

    snippet = verbatim_text[:_SNIPPET_MAX_LEN]
    if len(verbatim_text) > _SNIPPET_MAX_LEN:
        snippet += "..."

    if source.contains(verbatim_text):
        verbatim_checks.append((context_name, True, snippet))
    else:
        errors.append(
            f"[{context_name}] Referential Integrity Violation! "
            f'verbatim_text not found in source: "{verbatim_text}"'
        )
        verbatim_checks.append((context_name, False, snippet))


def _walk_provenances_and_dates(obj, context_name, source, errors, verbatim_checks):
    if isinstance(obj, dict):
        for date_key in _DATE_FIELDS:
            if date_key in obj and not is_valid_iso_date(obj[date_key]):
                errors.append(
                    f"[{context_name}.{date_key}] Invalid ISO date: {obj[date_key]!r} "
                    f"{_ISO_DATE_HINT}"
                )

        if "provenance" in obj:
            _validate_provenance_entry(
                obj["provenance"], context_name, source, errors, verbatim_checks
            )

        for key, val in obj.items():
            # Provenance was validated above; recursing would double-report its date_of_service.
            if key == "provenance":
                continue
            _walk_provenances_and_dates(val, f"{context_name}.{key}", source, errors, verbatim_checks)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _walk_provenances_and_dates(item, f"{context_name}[{idx}]", source, errors, verbatim_checks)


def _print_audit_report(verbatim_checks, errors):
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

    if errors:
        _safe_print("\nERRORS FOUND:")
        for err in errors:
            _safe_print(f"  [ERROR] {err}")
        return

    _safe_print("\n[OK] ALL REFERENTIAL INTEGRITY AND SCHEMA CHECKS PASSED WITH 100% FIDELITY.")


def validate_extraction(json_path, source_chart_path, schema_path=None):
    resolved_schema = DEFAULT_SCHEMA_PATH if schema_path is None else schema_path
    schema = _load_json_file(resolved_schema, "schema")
    if schema is None:
        return False

    extraction = _load_json_file(json_path, "extraction JSON")
    if extraction is None:
        return False

    raw_source = _load_source_text(source_chart_path)
    if raw_source is None:
        return False

    source = _SourceText(raw_source)

    _safe_print("=" * 80)
    _safe_print(f"VALIDATING EXTRACTION: {os.path.basename(str(json_path))}")
    _safe_print(f"SOURCE DOCUMENT:       {os.path.basename(str(source_chart_path))}")
    _safe_print("=" * 80)

    errors = validate_against_schema(extraction, schema)
    errors.extend(_check_patient_isolation(extraction, source))
    errors.extend(_check_document_metadata_dates(extraction))

    verbatim_checks = []
    _walk_provenances_and_dates(extraction, "ROOT", source, errors, verbatim_checks)
    if not verbatim_checks:
        errors.append("No provenance entries found to verify")

    errors.extend(_check_care_gaps(extraction))
    _print_audit_report(verbatim_checks, errors)
    return not errors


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
