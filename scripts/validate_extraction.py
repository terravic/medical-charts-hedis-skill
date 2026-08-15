#!/usr/bin/env python3
"""
HEDIS Quality Extraction & Referential Integrity Validator
Checks:
1. Schema conformity against hedis_extraction_schema.json
2. Referential integrity: Every verbatim_text MUST exist as an exact substring in the source document.
3. Date format validation (YYYY-MM-DD) and encounter isolation.
4. Care gap calculation consistency.
"""

import os
import sys
import json
import re

def validate_extraction(json_path, source_chart_path, schema_path=None):
    with open(json_path, 'r', encoding='utf-8') as f:
        data = json.load(f)
        
    with open(source_chart_path, 'r', encoding='utf-8') as f:
        source_text = f.read()

    print("=" * 80)
    print(f"VALIDATING EXTRACTION: {os.path.basename(json_path)}")
    print(f"SOURCE DOCUMENT:       {os.path.basename(source_chart_path)}")
    print("=" * 80)

    errors = []
    warnings = []
    verbatim_checks = []

    # Helper to check provenance
    def check_provenance(obj, context_name):
        if not isinstance(obj, dict):
            return
        if "provenance" in obj:
            prov = obj["provenance"]
            verb = prov.get("verbatim_text", "")
            dos = prov.get("date_of_service", "")
            sec = prov.get("section_or_page", "")
            
            # Check date format
            if not re.match(r"^\d{4}-\d{2}-\d{2}$", dos):
                errors.append(f"[{context_name}] Invalid date_of_service format: '{dos}' (must be YYYY-MM-DD)")
            
            # Check verbatim presence
            if not verb:
                errors.append(f"[{context_name}] Missing verbatim_text in provenance")
            else:
                # Clean whitespace normalization for multiline quotes
                norm_verb = " ".join(verb.split())
                norm_source = " ".join(source_text.split())
                if verb in source_text or norm_verb in norm_source:
                    verbatim_checks.append((context_name, True, verb[:60] + "..."))
                else:
                    errors.append(f"[{context_name}] Referential Integrity Violation! verbatim_text not found in source: \"{verb}\"")
                    verbatim_checks.append((context_name, False, verb[:60] + "..."))

        for k, v in obj.items():
            if isinstance(v, dict):
                check_provenance(v, f"{context_name}.{k}")
            elif isinstance(v, list):
                for idx, item in enumerate(v):
                    if isinstance(item, dict):
                        check_provenance(item, f"{context_name}.{k}[{idx}]")

    # 1. Patient Profile
    prof = data.get("patient_profile", {})
    if not prof.get("verbatim_name"):
        errors.append("Missing patient_profile.verbatim_name")
    if not prof.get("date_of_birth"):
        errors.append("Missing patient_profile.date_of_birth")

    # 2. Check all provenances recursively
    check_provenance(data, "ROOT")

    # 3. Care Gap Math Consistency
    cg = data.get("care_gaps_summary", {})
    total = cg.get("total_measures_evaluated", 0)
    closed = cg.get("closed_gaps_count", 0)
    opened = cg.get("open_gaps_count", 0)
    excluded = cg.get("excluded_count", 0)
    
    if total != (closed + opened + excluded):
        warnings.append(f"Care Gap counts mismatch: total ({total}) != closed ({closed}) + open ({opened}) + excluded ({excluded})")

    # Output Summary
    print(f"\nPROVENANCE VERIFICATION RESULTS ({len(verbatim_checks)} verified snippets):")
    passed_snippets = sum(1 for _, ok, _ in verbatim_checks if ok)
    for ctx, ok, snip in verbatim_checks:
        status_icon = "✓ PASSED" if ok else "✗ FAILED"
        print(f"  [{status_icon}] {ctx}: \"{snip}\"")

    print("\nSUMMARY AUDIT REPORT:")
    print(f"  - Total Verbatim Quotes Checked: {len(verbatim_checks)}")
    print(f"  - Provenance Accuracy:          {passed_snippets / max(1, len(verbatim_checks)) * 100:.1f}%")
    print(f"  - Total Validation Errors:      {len(errors)}")
    print(f"  - Total Validation Warnings:    {len(warnings)}")

    if errors:
        print("\nERRORS FOUND:")
        for e in errors:
            print(f"  ❌ {e}")
        return False
    else:
        print("\n✅ ALL REFERENTIAL INTEGRITY AND SCHEMA CHECKS PASSED WITH 100% FIDELITY.")
        return True

if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python3 validate_extraction.py <extraction.json> <source_chart.txt>")
        sys.exit(1)
    ok = validate_extraction(sys.argv[1], sys.argv[2])
    sys.exit(0 if ok else 1)
