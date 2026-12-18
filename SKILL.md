---
name: clinical-chart-hedis-extractor
description: >-
  Extracts HEDIS, QRS, and CMS Star Ratings quality measures, clinical metrics,
  and care gaps from medical charts (PDF/text/scanned EHR notes), enforcing strict
  referential integrity, verbatim quote provenance, and multi-domain clinical validation.
---

# Clinical Chart HEDIS/QRS Quality Measures Extractor

An enterprise-grade agent skill for extracting Healthcare Effectiveness Data and Information Set (HEDIS), Quality Rating System (QRS), and CMS Star Ratings clinical quality measures, laboratory metrics, vital signs, and open care gaps from unstructured and semi-structured medical charts.

This skill is engineered for use in Gemini Enterprise and multi-agent clinical chart review pipelines.

--------------------------------------------------------------------------------

## 1. Architectural Principles & Invariants

When analyzing medical records (whether narrative clinical progress notes, discharge summaries, laboratory flowsheets, or multi-page PDF continuity packets), you MUST enforce three core invariants:

1. **Strict Context Isolation (Zero Cross-Patient Contamination)**:
   - Every execution operates strictly on a single patient record.
   - You must validate that all pages, lab slips, and consultation notes belong to the same patient (`verbatim_name`, `date_of_birth`, `identifiers`).
   - If a multi-patient document is detected, isolate and parse each patient context independently without mingling measurements.

2. **Verbatim Provenance & Referential Integrity**:
   - Every extracted clinical metric, laboratory result, vital sign, screening procedure, and care gap decision MUST be anchored to an exact, character-for-character quote (`verbatim_text`) from the raw text or PDF page.
   - You must never synthesize, approximate, or hallucinate a clinical value or quote.
   - For every finding, record:
     - `source_file`: Path or filename of the document analyzed.
     - `section_or_page`: Page number (e.g. `Page 2`) and/or clinical section title (e.g. `LABORATORY FLOWSHEET`).
     - `verbatim_text`: Exact verbatim string from the chart.
     - `date_of_service`: The clinical encounter date or specimen collection date in `YYYY-MM-DD` format (never the execution timestamp).

3. **Standardized Clinical Ontologies & Rule Compliance**:
   - Map extracted findings to standard clinical codes: LOINC (labs), CPT/HCPCS (procedures), CPT Category II (quality tracking), and ICD-10-CM (diagnoses).
   - Evaluate measure status against NCQA HEDIS / CMS Star specs: `CLOSED_MET`, `OPEN_GAP`, `EXCLUDED`, or `NOT_APPLICABLE`.

--------------------------------------------------------------------------------

## 2. Core Quality Measure Domains & Clinical Rules

### 2.1 Diabetes Care Domain
- **Glycemic Status Assessment (GSD / HBD)**:
  - **Metric**: Hemoglobin A1c (LOINC: `4548-4`, `17856-6`).
  - **Rule**: Extract the complete longitudinal trajectory; identify the *most recent* reading in the measurement year.
  - **Thresholds**:
    - Good Control: `< 8.0%` (CPT II `3044F` for `< 7.0%`, `3051F` for `7.0% - 7.9%`).
    - Intermediate Control: `8.0% - 9.0%` (CPT II `3052F`).
    - Poor Control: `> 9.0%` (CPT II `3046F`).
- **Kidney Health Evaluation for Patients with Diabetes (KED)**:
  - **Rule**: Requires **BOTH** an eGFR test (LOINC: `33914-3`, `48642-3`) AND a quantitative Urine Albumin-to-Creatinine Ratio (uACR, LOINC: `14959-1`) during the measurement year.
  - *Gotcha*: Routine dipstick protein does NOT satisfy uACR; a quantitative ratio is mandatory.
- **Diabetic Retinal Eye Exam (EED)**:
  - **Rule**: Dilated eye exam or digital retinal imaging read by an eye care specialist (Optometrist `OD` or Ophthalmologist `MD/DO`) in the measurement year (or negative exam in the prior year). CPT II: `2022F`, `2024F`, `3072F`.
- **Statin Use in Persons with Diabetes (SUPD / SPD)**:
  - **Rule**: Patients 40–75 with diabetes must have an active prescription for a statin medication (e.g. Atorvastatin, Rosuvastatin, Simvastatin).

### 2.2 Cardiovascular Health Domain
- **Controlling High Blood Pressure (CBP)**:
  - **Rule**: Most recent outpatient reading must be `< 140/90 mmHg` (Systolic `< 140` AND Diastolic `< 90`).
  - **Multiple Readings Rule**: If multiple blood pressures are recorded on the same date of service (e.g., triage BP 148/92 and repeat sitting BP 128/78), **always extract both but use the lowest or final confirmed reading** to determine quality compliance.
  - *Gotcha*: BPs taken in the Emergency Department or during an acute inpatient stay are excluded from CBP scoring.
- **Statin Therapy for Patients with Cardiovascular Disease (SPC)**:
  - **Rule**: Patients with clinical ASCVD (prior MI, CABG, PCI, Angina, Stroke) must have an active high-intensity (Atorvastatin 40/80 mg, Rosuvastatin 20/40 mg) or moderate-intensity statin.

### 2.3 Preventive Cancer Screening Domain
- **Colorectal Cancer Screening (COL)**:
  - Any of the following satisfied within the allowable lookback window:
    - Colonoscopy within **10 years** (Measurement Year + 9 prior years).
    - FIT-DNA (Cologuard) within **3 years** (Measurement Year + 2 prior years).
    - FOBT / FIT within the **measurement year**.
    - Flexible Sigmoidoscopy or CT Colonography within **5 years**.
- **Breast Cancer Screening (BCS / BCS-E)**:
  - Screening or diagnostic bilateral mammogram performed within the past **27 months** (Measurement Year + 1 prior calendar year + 3 months buffer). CPT: `77067`, `77063`.
- **Cervical Cancer Screening (CCS)**:
  - Cervical cytology (Pap) within **3 years** (ages 21–64) OR hrHPV test / Cytology co-testing within **5 years** (ages 30–64).

### 2.4 Care for Older Adults (COA) & Transitions of Care (TRC)
- **Advance Care Planning (COA-ACP)**:
  - Documentation of advance directives, healthcare proxy, living will, POLST/MOLST, surrogate decision-maker, or direct discussion during the measurement year (CPT II `1157F`, `1158F`).
- **Medication Review (COA-MR)**:
  - Documented review of the complete active medication list by a prescribing clinician or clinical pharmacist (CPT II `1159F`).
- **Functional Status Assessment (COA-FSA)**:
  - Assessment of ADLs, IADLs, cognitive status, or ambulation/mobility (CPT II `1170F`).
- **Pain Assessment (COA-PA)**:
  - Standardized evaluation of pain (0–10 scale, Wong-Baker, or documented absence of pain) (CPT II `1125F`, `1126F`).
- **Medication Reconciliation Post-Discharge (TRC-MRP / MRP)**:
  - Formal reconciliation of discharge medications against outpatient regimens within **30 days** of acute inpatient discharge (CPT II `1159F`).

### 2.5 Behavioral Health & Social Needs
- **Depression Screening and Follow-Up (DSF / CDF)**:
  - Standardized screening tool (PHQ-9, PHQ-2, GDS). If positive (PHQ-9 >= 10), documentation of a clear follow-up plan (medication change, therapy referral, safety check).
- **Social Need Screening and Intervention (SNS-E)**:
  - Screening for food insecurity, housing instability, transportation barriers, or financial strain (ICD-10 `Z59.x`).

--------------------------------------------------------------------------------

## 3. Step-by-Step Extraction Workflow

Follow this 7-step extraction pipeline on every medical chart:

```
[Input Chart (Text / PDF)]
          │
          ▼
┌────────────────────────────────────────────────────────┐
│ Step 1: Patient Profile & Context Isolation            │
│  - Extract Name, DOB, Plan ID verbatim                 │
│  - Validate consistent patient across all pages        │
└─────────────────────────┬──────────────────────────────┘
                          │
                          ▼
┌────────────────────────────────────────────────────────┐
│ Step 2: Temporal Anchor & Encounter Parsing            │
│  - Identify all Dates of Service (Encounter, Lab, etc.)│
│  - Classify encounter types & attending providers      │
└─────────────────────────┬──────────────────────────────┘
                          │
                          ▼
┌────────────────────────────────────────────────────────┐
│ Step 3: Clinical Measurements & Vitals Extraction      │
│  - Parse Blood Pressures (triage vs repeat, lowest)    │
│  - Extract Lab Flowsheets (A1c, eGFR, Creatinine, uACR)│
│  - Standardize units, reference ranges, abnormal flags │
└─────────────────────────┬──────────────────────────────┘
                          │
                          ▼
┌────────────────────────────────────────────────────────┐
│ Step 4: Diagnostic Reports & Procedures Parsing        │
│  - Mammograms, Colonoscopies, Eye Exams, DEXA, Pap     │
│  - Verify provider specialty & lookback compliance     │
└─────────────────────────┬──────────────────────────────┘
                          │
                          ▼
┌────────────────────────────────────────────────────────┐
│ Step 5: Older Adult, Care Transition & Screenings      │
│  - ACP, Functional Assessment, Pain Assessment         │
│  - Post-discharge Med Rec (<= 30 days of discharge)    │
│  - PHQ-9 Depression, SDOH screenings                   │
└─────────────────────────┬──────────────────────────────┘
                          │
                          ▼
┌────────────────────────────────────────────────────────┐
│ Step 6: Care Gap & Quality Measure Reconciliation      │
│  - Reconcile documented findings against measure specs │
│  - Assign Status: CLOSED_MET, OPEN_GAP, EXCLUDED       │
│  - Detail clinical rationale & actionable next steps   │
└─────────────────────────┬──────────────────────────────┘
                          │
                          ▼
┌────────────────────────────────────────────────────────┐
│ Step 7: Referential Integrity & Provenance Validation  │
│  - Verify exact verbatim quotes exist in source doc    │
│  - Emit validated JSON matching official schema        │
└────────────────────────────────────────────────────────┘
```

--------------------------------------------------------------------------------

## 4. Structured JSON Output Specification

All extractions must conform to `schemas/hedis_extraction_schema.json`. Example structure:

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
  "clinical_encounters": [
    {
      "encounter_id": "ENC-2026-0330",
      "date_of_service": "2026-03-30",
      "encounter_type": "Annual_Wellness_Visit",
      "attending_provider": "Sarah Jenkins, MD",
      "chief_complaint_or_reason": "Annual Comprehensive Wellness Visit and chronic disease management",
      "diagnoses": [
        {
          "icd10_code": "E11.22",
          "description": "Type 2 diabetes mellitus with diabetic chronic kidney disease",
          "clinical_status": "Active"
        }
      ],
      "provenance": {
        "source_file": "chart_1_eleanor_vance.pdf",
        "section_or_page": "Page 1 - CLINICAL PROGRESS NOTE",
        "verbatim_text": "Patient presents for her scheduled Annual Comprehensive Wellness Visit and chronic disease management.",
        "date_of_service": "2026-03-30"
      }
    }
  ],
  "vital_signs": [
    {
      "measurement_name": "Blood_Pressure",
      "verbatim_name": "Blood Pressure (Sitting, Right Arm)",
      "date_of_service": "2026-03-30",
      "systolic_value": 126,
      "diastolic_value": 76,
      "unit": "mmHg",
      "patient_position": "Sitting",
      "is_hedis_controlling_bp_eligible": true,
      "provenance": {
        "source_file": "chart_1_eleanor_vance.pdf",
        "section_or_page": "Page 1 - VITAL SIGNS FLOWSHEET",
        "verbatim_text": "BP (Repeat Sitting, Right Arm): 126/76 mmHg (Initial triage was 142/88 mmHg at 09:15 AM)",
        "date_of_service": "2026-03-30"
      }
    }
  ],
  "laboratory_results": [
    {
      "analyte_name": "HbA1c",
      "verbatim_name": "A1C-wb (Hemoglobin A1c)",
      "loinc_code": "4548-4",
      "date_of_service": "2026-03-30",
      "result_value": 6.8,
      "raw_result_string": "6.8 %",
      "unit": "%",
      "reference_range": "4.8 - 5.6 %",
      "abnormal_flag": "High",
      "hedis_relevance": {
        "measure_id": "GSD",
        "is_numerator_compliant": true,
        "interpretation": "Good Glycemic Control (< 8.0%)"
      },
      "provenance": {
        "source_file": "chart_1_eleanor_vance.pdf",
        "section_or_page": "Page 2 - COMPREHENSIVE LAB PANEL",
        "verbatim_text": "A1C-wb (Hemoglobin A1c) | 6.8 | % | 4.8 - 5.6 | H | Specimen: 03/30/2026",
        "date_of_service": "2026-03-30"
      }
    }
  ],
  "diagnostic_screenings": [],
  "medications_and_reconciliation": {
    "active_medications": [
      {
        "medication_name": "Atorvastatin Calcium",
        "dosage": "20 mg",
        "frequency": "Once daily at bedtime",
        "provenance": {
          "source_file": "chart_1_eleanor_vance.pdf",
          "section_or_page": "Page 1 - ACTIVE MEDICATIONS REVIEWED",
          "verbatim_text": "4. Atorvastatin Calcium 20 mg Oral Tablet - Take 1 tablet by mouth at bedtime",
          "date_of_service": "2026-03-30"
        }
      }
    ],
    "post_discharge_medication_reconciliation": {
      "performed": false,
      "provenance": {
        "source_file": "chart_1_eleanor_vance.pdf",
        "section_or_page": "Page 1 - ACTIVE MEDICATIONS REVIEWED",
        "verbatim_text": "Complete medication regimen reconciled and reviewed with patient by Dr. Sarah Jenkins, MD on 03/30/2026.",
        "date_of_service": "2026-03-30"
      }
    },
    "statin_therapy_assessment": {
      "statin_prescribed": true,
      "medication_name": "Atorvastatin Calcium 20 mg",
      "intensity_level": "Moderate",
      "indication": "Diabetes_Mellitus",
      "hedis_spc_supd_compliant": true,
      "provenance": {
        "source_file": "chart_1_eleanor_vance.pdf",
        "section_or_page": "Page 1 - ACTIVE MEDICATIONS REVIEWED",
        "verbatim_text": "4. Atorvastatin Calcium 20 mg Oral Tablet - Take 1 tablet by mouth at bedtime",
        "date_of_service": "2026-03-30"
      }
    }
  },
  "assessments_and_care_planning": {
    "advance_care_planning": {
      "documented": true,
      "date_of_service": "2026-03-30",
      "cpt_category_ii_code": "1157F",
      "hedis_coa_acp_compliant": true,
      "provenance": {
        "source_file": "chart_1_eleanor_vance.pdf",
        "section_or_page": "Page 4 - BEHAVIORAL HEALTH & CARE FOR OLDER ADULTS",
        "verbatim_text": "CPT II Quality Code: 1157F (Advance care planning document in medical record).",
        "date_of_service": "2026-03-30"
      }
    },
    "functional_status_assessment": {
      "documented": true,
      "date_of_service": "2026-03-30",
      "cpt_category_ii_code": "1170F",
      "hedis_coa_fsa_compliant": true,
      "provenance": {
        "source_file": "chart_1_eleanor_vance.pdf",
        "section_or_page": "Page 4 - BEHAVIORAL HEALTH & CARE FOR OLDER ADULTS",
        "verbatim_text": "CPT II Quality Code: 1170F (Functional status assessed).",
        "date_of_service": "2026-03-30"
      }
    },
    "pain_assessment": {
      "documented": true,
      "date_of_service": "2026-03-30",
      "pain_score": "0/10",
      "cpt_category_ii_code": "1126F",
      "hedis_coa_pa_compliant": true,
      "provenance": {
        "source_file": "chart_1_eleanor_vance.pdf",
        "section_or_page": "Page 4 - BEHAVIORAL HEALTH & CARE FOR OLDER ADULTS",
        "verbatim_text": "CPT II Quality Code: 1126F (Pain assessment conducted, no pain documented).",
        "date_of_service": "2026-03-30"
      }
    },
    "depression_screening": {
      "screened": true,
      "tool_name": "PHQ-9",
      "score": 4.0,
      "score_interpretation": "Negative",
      "follow_up_plan_documented": true,
      "hedis_dsf_compliant": true,
      "provenance": {
        "source_file": "chart_1_eleanor_vance.pdf",
        "section_or_page": "Page 4 - BEHAVIORAL HEALTH & CARE FOR OLDER ADULTS",
        "verbatim_text": "Total Score: 4 out of 27 (Interpretation: Minimal / In Remission)",
        "date_of_service": "2026-03-30"
      }
    },
    "social_determinants_of_health": {
      "screened": false,
      "domains_evaluated": [],
      "unmet_needs_identified": [],
      "interventions_referred": [],
      "hedis_sns_e_compliant": false,
      "provenance": {
        "source_file": "chart_1_eleanor_vance.pdf",
        "section_or_page": "Page 1 - CLINICAL PROGRESS NOTE",
        "verbatim_text": "Patient presents for her scheduled Annual Comprehensive Wellness Visit and chronic disease management.",
        "date_of_service": "2026-03-30"
      }
    }
  },
  "hedis_quality_measures": [
    {
      "measure_id": "GSD",
      "measure_name": "Glycemic Status Assessment for Patients with Diabetes (<8.0% Control)",
      "measure_domain": "Diabetes_Care",
      "status": "CLOSED_MET",
      "target_value_or_criteria": "HbA1c < 8.0%",
      "actual_extracted_value": "6.8%",
      "clinical_finding_summary": "Most recent HbA1c is 6.8% on 03/30/2026, meeting the HEDIS benchmark for good glycemic control.",
      "standard_code_mapped": "CPT II 3044F (A1c < 7.0) / 3051F (A1c 7.0-7.9)",
      "provenance": {
        "source_file": "chart_1_eleanor_vance.pdf",
        "section_or_page": "Page 2 - COMPREHENSIVE LAB PANEL",
        "verbatim_text": "A1C-wb (Hemoglobin A1c) | 6.8 | % | 4.8 - 5.6 | H | Specimen: 03/30/2026",
        "date_of_service": "2026-03-30"
      }
    },
    {
      "measure_id": "KED",
      "measure_name": "Kidney Health Evaluation for Patients with Diabetes",
      "measure_domain": "Diabetes_Care",
      "status": "OPEN_GAP",
      "target_value_or_criteria": "eGFR AND uACR completed in measurement year",
      "actual_extracted_value": "eGFR 52.0 done; uACR pending",
      "clinical_finding_summary": "eGFR completed on 03/30/2026; quantitative uACR overdue for 2026.",
      "standard_code_mapped": "LOINC 33914-3 / LOINC 14959-1",
      "provenance": {
        "source_file": "chart_1_eleanor_vance.pdf",
        "section_or_page": "Page 3 - QUALITY REGISTRY & CARE GAPS",
        "verbatim_text": "KED - Kidney Health Evaluation: OPEN GAP. eGFR completed (52 ml/min/1.73m2), uACR pending/not completed in 2026.",
        "date_of_service": "2026-03-30"
      }
    }
  ],
  "care_gaps_summary": {
    "total_measures_evaluated": 2,
    "closed_gaps_count": 1,
    "open_gaps_count": 1,
    "excluded_count": 0,
    "open_action_items": [
      {
        "measure_id": "KED",
        "gap_description": "Urine Albumin-to-Creatinine Ratio (uACR) test overdue for measurement year 2026.",
        "recommended_clinical_action": "Order random spot urine microalbumin and urine creatinine ratio panel at next follow-up visit.",
        "target_completion_window": "Prior to 12/31/2026",
        "priority_level": "High",
        "provenance": {
          "source_file": "chart_1_eleanor_vance.pdf",
          "section_or_page": "Page 3 - QUALITY REGISTRY & CARE GAPS",
          "verbatim_text": "KED - Kidney Health Evaluation: OPEN GAP. eGFR completed (52 ml/min/1.73m2), uACR pending/not completed in 2026.",
          "date_of_service": "2026-03-30"
        }
      }
    ]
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

--------------------------------------------------------------------------------

## 5. Clinical Extraction Gotchas & Anti-Patterns

| Category | Gotcha / Trap | Correct Handling |
| :--- | :--- | :--- |
| **Blood Pressure** | Triage BP elevated (152/94), repeat BP normal (128/78). | Always extract both readings; use the **lowest confirmed reading** for HEDIS CBP status. |
| **Kidney Health** | Urinalysis shows "Protein: Negative" or "Trace". | Flag uACR as **UNMET**. Dipstick protein is invalid for KED; quantitative uACR (`82043`/`82570`) is required. |
| **Eye Exam** | PCP writes "Fundi normal, no papilledema". | Flag EED as **UNMET** unless performed by an eye specialist (OD/Ophthalmologist) or via retinal imaging system. |
| **Colonoscopy** | Patient says "I had a colonoscopy about 8 years ago at St. Jude". | If exact date/report is unverified in chart, note as historical finding and check if within 10-year lookback. |
| **Mammogram** | Unilateral diagnostic mammogram for right breast pain. | Flag BCS as **UNMET** unless bilateral screening is completed or bilateral mastectomy is documented. |
| **Med Reconciliation** | Discharge note lists discharge meds, but no outpatient PCP review. | MRP is only met if outpatient provider/pharmacist reconciles list **within 30 days post-discharge**. |
| **Negation & History** | "Patient denies personal history of colon cancer; father had polyps." | Do NOT extract as positive finding for the patient; recognize negation and family history distinctions. |
| **Dates of Service** | Software run date vs clinical specimen/note date. | Always use the **clinical encounter/specimen date** as `date_of_service`. NEVER substitute the script execution date. |

--------------------------------------------------------------------------------

## 6. Verification and Quality Assurance Checklist

Before finalizing an extraction report:
1. [ ] **Verbatim Quotes**: Every `provenance.verbatim_text` exists word-for-word in the document.
2. [ ] **Patient Integrity**: All extracted elements belong strictly to the target patient.
3. [ ] **Dates**: All dates are in `YYYY-MM-DD` ISO format.
4. [ ] **Schema Conformance**: JSON validates against `schemas/hedis_extraction_schema.json`.
5. [ ] **Care Gap Math**: `total_measures_evaluated = closed_gaps_count + open_gaps_count + excluded_count (+ not_applicable_count)`.
