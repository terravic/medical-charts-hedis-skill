# Clinical Chart HEDIS / QRS Quality Measures Extractor

An enterprise-grade agent skill and clinical evaluation framework for extracting **Healthcare Effectiveness Data and Information Set (HEDIS)**, **Quality Rating System (QRS)**, and **CMS Star Ratings** clinical quality measures, laboratory flowsheets, vital signs, and open care gaps from unstructured and semi-structured electronic health records (EHRs), narrative progress notes, and PDF medical continuity charts.

<p align="center">
  <img src="assets/clinical_skill_action.jpg" alt="Clinical Chart HEDIS Quality Measures Extractor in Action" width="100%">
</p>

---

## Table of Contents

- [Overview & Core Value](#overview--core-value)
- [Key Architectural Invariants](#key-architectural-invariants)
- [Repository Structure](#repository-structure)
- [7-Step Clinical Extraction Pipeline](#7-step-clinical-extraction-pipeline)
- [Supported Quality Measures & Domains](#supported-quality-measures--domains)
- [JSON Output Schema & Specification](#json-output-schema--specification)
- [Clinical Extraction Gotchas & Rules](#clinical-extraction-gotchas--rules)
- [Testing & Validation Guide](#testing--validation-guide)
  - [1. Running the Automated Python Test Suite](#1-running-the-automated-python-test-suite)
  - [2. Using the Referential Integrity & Schema CLI Validator](#2-using-the-referential-integrity--schema-cli-validator)
  - [3. End-to-End Extraction Pipeline via Python](#3-end-to-end-extraction-pipeline-via-python)
- [Sample Clinical Test Cases & Synthetic Data Notice](#sample-clinical-test-cases--synthetic-data-notice)
- [Compliance & Standards Reference](#compliance--standards-reference)
- [License](#license)

---

## Overview & Core Value

Health plans and health systems must review millions of pages of clinical documentation annually to calculate quality scores (HEDIS / CMS Stars / QRS) and close care gaps. Manual abstraction is slow, costly, and prone to error.

This skill equips AI agents and automated pipelines with rigorous medical chart review logic, combining:
1. **Multi-Domain Clinical Quality Ontologies** (LOINC, CPT, CPT Category II, HCPCS, ICD-10-CM).
2. **Strict Referential Integrity**: Zero-tolerance policy for hallucinations; every extracted metric, date, and care gap decision is anchored to an exact character-for-character quote from the chart.
3. **Deterministic Mathematical & Temporal Rules**: Strict enforcement of lookback windows, specimen collection dates (never execution timestamps), repeat blood pressure overrides, and post-discharge encounter timeframes.

---

## Key Architectural Invariants

| Principle | Invariant Rule |
| :--- | :--- |
| **Strict Context Isolation** | Every execution operates on a single patient record. Multi-page charts are validated for consistent patient name, DOB, and MRN to prevent cross-patient contamination. |
| **Verbatim Provenance** | Every clinical fact (lab result, blood pressure, screening, care gap) must cite its `source_file`, `section_or_page`, `date_of_service` (`YYYY-MM-DD`), and exact `verbatim_text`. |
| **Ontology Normalization** | Findings are mapped to standard clinical codes: LOINC for labs, CPT/HCPCS for procedures, CPT II for performance tracking, and ICD-10-CM for diagnoses. |
| **Measure Status Integrity** | Quality measures are classified strictly into `CLOSED_MET`, `OPEN_GAP`, `EXCLUDED`, or `NOT_APPLICABLE` based on NCQA / CMS specifications. |

---

## Repository Structure

```
medical-charts-hedis-skill/
├── SKILL.md                              # Core Agent Skill definition, instructions & invariants
├── README.md                             # Comprehensive project documentation
├── LICENSE                               # Apache License Version 2.0
├── assets/
│   └── clinical_skill_action.jpg         # Visual workflow diagram and dashboard preview
├── schemas/
│   └── hedis_extraction_schema.json      # Formal JSON Schema for extraction payloads
├── references/
│   └── hedis_measures_reference.md       # Clinical measure definitions, codes & lookback windows
├── scripts/
│   └── validate_extraction.py            # Standalone CLI validation & referential integrity script
├── tests/
│   ├── __init__.py
│   └── test_hedis_skill.py               # Unit, integration & adversarial validator test suite
└── test_charts/
    ├── chart_1_eleanor_vance.pdf         # Patient 1: Type 2 Diabetes, HTN, Preventive (PDF)
    ├── chart_1_eleanor_vance.txt         # Patient 1: Text format
    ├── chart_1_extraction.json           # Patient 1: Ground truth extracted JSON
    ├── chart_2_marcus_thorne.pdf         # Patient 2: Inpatient Post-Discharge, CVD, Fracture (PDF)
    ├── chart_2_marcus_thorne.txt         # Patient 2: Text format
    ├── chart_2_extraction.json           # Patient 2: Ground truth extracted JSON
    ├── chart_3_beatrice_soto.pdf         # Patient 3: Well-Woman Preventive, SDOH (PDF)
    ├── chart_3_beatrice_soto.txt         # Patient 3: Text format
    └── chart_3_extraction.json           # Patient 3: Ground truth extracted JSON
```

---

## 7-Step Clinical Extraction Pipeline

```
[Input Medical Chart (PDF / EHR Text)]
                 │
                 ▼
┌────────────────────────────────────────────────────────┐
│ Step 1: Patient Profile & Context Isolation            │
│  - Extract Name, DOB, Plan ID, MRN verbatim            │
│  - Verify consistent identity across all chart pages   │
└────────────────────────┬───────────────────────────────┘
                         │
                         ▼
┌────────────────────────────────────────────────────────┐
│ Step 2: Temporal Anchor & Encounter Parsing            │
│  - Identify clinical Dates of Service (YYYY-MM-DD)     │
│  - Classify encounter types & attending providers      │
└────────────────────────┬───────────────────────────────┘
                         │
                         ▼
┌────────────────────────────────────────────────────────┐
│ Step 3: Clinical Measurements & Vitals Extraction      │
│  - Parse Blood Pressures (triage vs repeat, lowest)    │
│  - Extract Lab Flowsheets (A1c, eGFR, Creatinine, uACR)│
│  - Standardize units, ranges, abnormal flags           │
└────────────────────────┬───────────────────────────────┘
                         │
                         ▼
┌────────────────────────────────────────────────────────┐
│ Step 4: Diagnostic Reports & Procedures Parsing        │
│  - Mammograms, Colonoscopies, Eye Exams, DEXA, Pap     │
│  - Verify provider specialty & lookback compliance     │
└────────────────────────┬───────────────────────────────┘
                         │
                         ▼
┌────────────────────────────────────────────────────────┐
│ Step 5: Older Adult, Care Transition & Screenings      │
│  - Advance Care Planning (ACP), Functional/Pain Status │
│  - Post-discharge Med Rec (<= 30 days of discharge)    │
│  - PHQ-9 Depression, SDOH Social Needs screenings      │
└────────────────────────┬───────────────────────────────┘
                         │
                         ▼
┌────────────────────────────────────────────────────────┐
│ Step 6: Care Gap & Quality Measure Reconciliation      │
│  - Reconcile findings against NCQA / CMS Star specs    │
│  - Assign Status: CLOSED_MET, OPEN_GAP, EXCLUDED       │
│  - Generate actionable clinical follow-up items        │
└────────────────────────┬───────────────────────────────┘
                         │
                         ▼
┌────────────────────────────────────────────────────────┐
│ Step 7: Referential Integrity & Provenance Validation  │
│  - Verify exact verbatim quotes exist in source doc    │
│  - Emit validated JSON conforming to official schema   │
└────────────────────────────────────────────────────────┘
```

---

## Supported Quality Measures & Domains

For detailed clinical specifications and code sets, see [references/hedis_measures_reference.md](references/hedis_measures_reference.md).

| Domain | Measure ID | Measure Name | Key Benchmark / Lookback Criteria |
| :--- | :--- | :--- | :--- |
| **Diabetes Care** | **GSD / HBD** | Glycemic Status Assessment | Most recent HbA1c in measurement year (< 8.0% Good, > 9.0% Poor) |
| | **KED** | Kidney Health Evaluation | **Both** eGFR and quantitative uACR in measurement year |
| | **EED** | Retinal Eye Exam | Dilated/retinal imaging by OD/Ophthalmologist (MY or prior year if negative) |
| | **SUPD** | Statin Use in Diabetes | Active statin prescription in patients 40–75 with diabetes |
| **Cardiovascular** | **CBP** | Controlling High Blood Pressure | Most recent outpatient reading < 140/90 mmHg (lowest repeat reading used) |
| | **SPC** | Statin Therapy for CVD | High- or moderate-intensity statin for patients with clinical ASCVD |
| **Cancer Screenings** | **COL** | Colorectal Cancer Screening | Colonoscopy (10 yrs), FIT-DNA (3 yrs), FOBT/FIT (MY), Sigmoidoscopy (5 yrs) |
| | **BCS / BCS-E** | Breast Cancer Screening | Bilateral screening mammogram within past 27 months (females 50–74) |
| | **CCS** | Cervical Cancer Screening | Cervical cytology (3 yrs) or hrHPV co-testing (5 yrs) (females 21–64) |
| **Care for Older Adults** | **COA-ACP** | Advance Care Planning | Documented advance directive, proxy, or discussion during MY |
| | **COA-MR** | Medication Review | Review of active medication list by prescribing clinician / pharmacist |
| | **COA-FSA** | Functional Status Assessment | Documented assessment of ADLs, IADLs, cognition, or mobility |
| | **COA-PA** | Pain Assessment | Standardized pain evaluation (0–10 scale or documented absence) |
| **Care Transitions** | **TRC-MRP** | Post-Discharge Med Rec | Medication reconciliation within **30 days** of acute inpatient discharge |
| **Bone Health** | **OMW** | Osteoporosis Management | Bone mineral density test (DEXA) or Rx for osteoporosis drug within 6 months of fracture |
| **Behavioral & Social** | **DSF / CDF** | Depression Screening & Follow-Up | Standardized screening (PHQ-9/PHQ-2) with follow-up plan if positive |
| | **SNS-E** | Social Need Screening & Intervention | Screening for food, housing, transportation insecurity (ICD-10 Z59.x) |
| | **AIS-E** | Adult Immunization Status | Influenza, Td/Tdap, Zoster, and Pneumococcal vaccination compliance |

---

## JSON Output Schema & Specification

Every extraction produces a structured JSON document conforming to [schemas/hedis_extraction_schema.json](schemas/hedis_extraction_schema.json).

### Key Output Sections

```json
{
  "patient_profile": {
    "verbatim_name": "VANCE, ELEANOR V.",
    "normalized_name": "Eleanor V. Vance",
    "date_of_birth": "1954-11-14",
    "verbatim_dob": "11/14/1954",
    "gender": "Female",
    "identifiers": [
      { "type": "Member_ID", "value": "MED-8849201-A" },
      { "type": "MRN", "value": "MRN-4920188" }
    ],
    "coverage_plan": "Medicare Advantage Complete HMO"
  },
  "document_metadata": {
    "source_file": "chart_1_eleanor_vance.pdf",
    "document_type": "Comprehensive Annual Wellness Visit & Clinical Flowsheet",
    "dates_of_service_found": ["2026-03-30", "2026-03-15"],
    "facility_name": "Oakridge Health System - Internal Medicine Center",
    "primary_provider": {
      "name": "Dr. Sarah Jenkins, MD",
      "role": "Attending Physician",
      "npi": "1497820134",
      "specialty": "Internal Medicine"
    },
    "total_pages": 4
  },
  "clinical_encounters": [...],
  "vital_signs": [...],
  "laboratory_results": [...],
  "diagnostic_screenings": [...],
  "medications_and_reconciliation": {...},
  "assessments_and_care_planning": {...},
  "hedis_quality_measures": [...],
  "care_gaps_summary": {
    "total_measures_evaluated": 8,
    "closed_gaps_count": 6,
    "open_gaps_count": 2,
    "excluded_count": 0,
    "open_action_items": [...]
  },
  "extraction_metadata": {
    "extractor_version": "2.0.0",
    "extraction_timestamp_utc": "2026-08-15T19:20:00Z",
    "referential_integrity_verified": true,
    "provenance_accuracy_pct": 100.0,
    "notes_or_warnings": []
  }
}
```

---

## Clinical Extraction Gotchas & Rules

| Category | Gotcha / Trap | Correct Extraction Handling |
| :--- | :--- | :--- |
| **Blood Pressure** | Triage BP elevated (148/92), repeat BP normal (126/76). | Extract both readings; use the **lowest confirmed reading** for HEDIS CBP status. |
| **Kidney Health** | Urinalysis shows "Protein: Negative" or "Trace". | Flag uACR as **UNMET**. Dipstick protein is invalid for KED; quantitative uACR (`82043`/`82570`) is required. |
| **Eye Exam** | PCP notes "Fundi normal, no papilledema". | Flag EED as **UNMET** unless performed by an eye specialist (OD/Ophthalmologist) or via retinal imaging system. |
| **Mammogram** | Unilateral diagnostic mammogram for breast pain. | Flag BCS as **UNMET** unless bilateral screening is completed or bilateral mastectomy is documented. |
| **Med Reconciliation** | Hospital discharge summary lists medications. | MRP is only met if outpatient provider/pharmacist reconciles list **within 30 days post-discharge**. |
| **Negation & History** | "Patient denies personal history of colon cancer; father had polyps." | Do NOT extract as positive finding for the patient; distinguish between family history and patient findings. |
| **Dates of Service** | Software run date vs specimen/encounter date. | Always use the **clinical specimen/encounter date** as `date_of_service`. Never substitute the script execution timestamp. |

---

## Testing & Validation Guide

### 1. Running the Automated Python Test Suite

The project includes a comprehensive test suite in [tests/test_hedis_skill.py](tests/test_hedis_skill.py) using Python's standard `unittest` library (zero external dependencies required).

#### Run directly:
```bash
python3 tests/test_hedis_skill.py
```

#### Or run with standard unittest discovery:
```bash
python3 -m unittest discover tests
```

#### What the test suite verifies:
- Automated positive test cases across all three clinical chart datasets (including PDF parity checks) plus negative/adversarial validator tests.
- Full JSON Schema validation against `schemas/hedis_extraction_schema.json`.
- Character-for-character **referential integrity** of all verbatim quotes against raw chart text.
- Strict calendar ISO `YYYY-MM-DD` date validation across all service and birth dates.
- Care gap mathematical accounting (`total == closed + open + excluded (+ not_applicable)`) and measure-list reconciliation.
- Domain-specific clinical rule execution (e.g. HbA1c control thresholds, repeat sitting BP logic, 30-day post-discharge med rec windows).

---

### 2. Using the Referential Integrity & Schema CLI Validator

Use [scripts/validate_extraction.py](scripts/validate_extraction.py) to audit any extracted JSON against its source document:

```bash
# Validate Patient 1 (Eleanor Vance)
python3 scripts/validate_extraction.py \
  test_charts/chart_1_extraction.json \
  test_charts/chart_1_eleanor_vance.txt

# Validate Patient 2 (Marcus Thorne)
python3 scripts/validate_extraction.py \
  test_charts/chart_2_extraction.json \
  test_charts/chart_2_marcus_thorne.txt

# Validate Patient 3 (Beatrice Soto)
python3 scripts/validate_extraction.py \
  test_charts/chart_3_extraction.json \
  test_charts/chart_3_beatrice_soto.txt
```

---

### 3. End-to-End Extraction Pipeline via Python

To automate extraction from raw charts using the Gemini platform and validate the results:

```python
import json
import subprocess
import sys
from google import genai
from google.genai import types

# 1. Load skill instructions, schema, and chart
with open("SKILL.md", "r", encoding="utf-8") as f:
    skill_instructions = f.read()

with open("schemas/hedis_extraction_schema.json", "r", encoding="utf-8") as f:
    schema = json.load(f)

with open("test_charts/chart_1_eleanor_vance.txt", "r", encoding="utf-8") as f:
    chart_text = f.read()

# 2. Call Gemini model
client = genai.Client()
prompt = f"""
{skill_instructions}

SOURCE MEDICAL CHART:
{chart_text}

Extract all HEDIS quality measures, vitals, labs, screenings, and care gaps conforming to the schema.
"""

response = client.models.generate_content(
    model="gemini-2.5-pro",
    contents=prompt,
    config=types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=schema,
    ),
)

# 3. Save extracted output
output_path = "test_charts/output_test.json"
with open(output_path, "w", encoding="utf-8") as f:
    f.write(response.text)

# 4. Verify referential integrity with the validator script
result = subprocess.run(
    [
        sys.executable,
        "scripts/validate_extraction.py",
        output_path,
        "test_charts/chart_1_eleanor_vance.txt",
    ],
    capture_output=True,
    text=True,
    encoding="utf-8",
    errors="replace",
    check=False,
)

print(result.stdout)
if result.returncode != 0:
    raise SystemExit(f"Validation failed (exit {result.returncode}):\n{result.stderr}")
```

---

## Sample Clinical Test Cases & Synthetic Data Notice

> [!NOTE]
> **Synthetic Data & Privacy Notice**:
> All patient names, profiles, identifiers (MRN, Plan IDs), clinical progress notes, laboratory flowsheets, diagnostic reports, and medical chart documents in `test_charts/` are **100% synthetically generated** for benchmarking, evaluation, and unit testing. They contain **zero Protected Health Information (PHI)** and do not depict or correspond to any actual individuals or patients.

| Dataset | Patient | Clinical Scenario | Key Measures Tested |
| :--- | :--- | :--- | :--- |
| [chart_1_eleanor_vance.pdf](test_charts/chart_1_eleanor_vance.pdf) | Eleanor Vance (71F) | Annual Wellness Visit with Type 2 Diabetes & Hypertension | • `GSD`: HbA1c 6.8% (`CLOSED_MET`)<br>• `CBP`: Repeat BP 126/76 (`CLOSED_MET`)<br>• `KED`: Missing uACR (`OPEN_GAP`)<br>• `BCS` & `COL`: Mammogram & Colonoscopy (`CLOSED_MET`) |
| [chart_2_marcus_thorne.pdf](test_charts/chart_2_marcus_thorne.pdf) | Marcus Thorne (78M) | Post-Discharge Follow-up (Acute STEMI & Distal Radius Fracture) | • `TRC-MRP`: Med Rec completed on Day 6 (`CLOSED_MET`)<br>• `SPC`: Atorvastatin 80 mg (`CLOSED_MET`)<br>• `OMW`: DEXA / Osteoporosis Rx pending (`OPEN_GAP`) |
| [chart_3_beatrice_soto.pdf](test_charts/chart_3_beatrice_soto.pdf) | Beatrice Soto (62F) | Comprehensive Well-Woman Exam & Social Determinants of Health | • `COL`, `BCS`, `CCS`: Full Preventive Screenings (`CLOSED_MET`)<br>• `SNS-E`: Transportation barrier identified & referred (`CLOSED_MET`)<br>• `DSF`: PHQ-9 negative (`CLOSED_MET`) |

---

## Compliance & Standards Reference

- **NCQA HEDIS MY2026**: National Committee for Quality Assurance Technical Specifications for Health Plans.
- **CMS Star Ratings**: Centers for Medicare & Medicaid Services Medicare Advantage & Part D Quality Ratings.
- **QRS**: Quality Rating System for Health Insurance Marketplace Plans.
- **HIPAA Privacy & Security**: Complies with Safe Harbor de-identification and isolation standards for automated clinical pipelines.

---

## License

This project is licensed under the **Apache License, Version 2.0**. See the [LICENSE](LICENSE) file for the full license text.
