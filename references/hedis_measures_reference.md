# HEDIS, QRS, and CMS Star Ratings Measure Reference Guide

This reference guide provides clinical definitions, standard coding systems (LOINC, CPT, CPT Category II, HCPCS, ICD-10-CM), numerator/denominator rules, exclusions, and lookback windows for quality measure extraction from electronic health records (EHR) and paper/PDF medical charts.

---

## 1. Diabetes Care Domain

### 1.1 Glycemic Status Assessment for Patients with Diabetes (GSD / HBD / CDC)
- **NCQA / HEDIS Measure IDs**: `GSD` (Glycemic Status Assessment), `HBD` (Hemoglobin A1c Control for Patients with Diabetes)
- **CMS Star Rating**: C13 / D-SNP Quality Measure
- **Target Population**: Patients 18–75 years of age with Type 1 or Type 2 Diabetes Mellitus.
- **Numerator Criteria**:
  - Most recent HbA1c level performed during the measurement year.
  - **Good Control**: HbA1c < 8.0% (CPT II `3044F` for < 7.0%, `3051F` for 7.0%–7.9%).
  - **Poor Control**: HbA1c > 9.0% (CPT II `3046F`) or missing/not performed.
  - **Intermediate Control**: HbA1c 8.0%–9.0% (CPT II `3052F`).
- **Standard Codes**:
  - LOINC: `4548-4` (Hemoglobin A1c/Hemoglobin.total in Blood), `17856-6`, `4549-2`, `96595-4`.
  - CPT Category I: `83036`, `83037`.
  - CPT Category II: `3044F` (A1c < 7.0%), `3051F` (7.0-7.9%), `3052F` (8.0-9.0%), `3046F` (> 9.0%).
- **Clinical Nuances & Gotchas**:
  - The *most recent* reading in the measurement year determines year-end quality compliance.
  - If multiple tests exist, extract the full longitudinal flowsheet, but tag the latest value as the primary HEDIS determinator.
  - Exclude gestational diabetes and steroid-induced hyperglycemia if no primary diabetes diagnosis exists.

---

### 1.2 Kidney Health Evaluation for Patients with Diabetes (KED)
- **NCQA / HEDIS Measure ID**: `KED`
- **Target Population**: Patients 18–85 years of age with Diabetes.
- **Numerator Criteria**:
  - Requires **BOTH** of the following completed within the measurement year:
    1. **Estimated Glomerular Filtration Rate (eGFR)** (or serum creatinine with reported eGFR calculation).
    2. **Urine Albumin-to-Creatinine Ratio (uACR)** (or simultaneous quantitative urine albumin and urine creatinine tests collected on the same date or within 4 days).
- **Standard Codes**:
  - **eGFR LOINC**: `33914-3`, `48642-3`, `48643-1`, `88294-4`, `98979-8`.
  - **Serum Creatinine LOINC**: `2160-0`, `38483-4`.
  - **uACR LOINC**: `14959-1` (Urine Albumin/Creatinine ratio), `9318-7`, `32294-1`.
  - **Urine Albumin / Microalbumin LOINC**: `1754-1`, `2888-6`, `14957-5`.
  - **CPT**: `82043` (Urine Microalbumin), `82570` (Urine Creatinine), `80048` / `80053` (BMP/CMP with eGFR).
- **Clinical Nuances & Gotchas**:
  - A routine urinalysis (dipstick protein `81000` / `81002`) does **NOT** meet the uACR requirement. A quantitative microalbumin-to-creatinine ratio is mandatory.
  - Patients with End-Stage Renal Disease (ESRD), ongoing dialysis, or kidney transplant prior to the measurement year are **EXCLUDED**.

---

### 1.3 Eye Exam for Patients with Diabetes (EED)
- **NCQA / HEDIS Measure ID**: `EED`
- **Target Population**: Patients 18–75 years of age with Diabetes.
- **Numerator Criteria**:
  - A retinal or dilated eye examination performed by an eye care professional (Optometrist `OD` or Ophthalmologist `MD/DO`) in the measurement year, OR
  - A negative retinal exam (no retinopathy) performed by an eye care professional in the year prior to the measurement year (bi-annual lookback).
- **Standard Codes**:
  - CPT II: `2022F` (Dilated retinal eye exam with interpretation by ophthalmologist/optometrist), `2024F` (Seven-field stereoscopic photos), `2026F` (Eye exam with evidence of retinopathy), `3072F` (Low risk, no retinopathy in prior year).
  - CPT I: `67028`, `92002`, `92004`, `92012`, `92014`, `92225`, `92226`, `92250`.
  - SNOMED-CT: `4201000179104`, `4202000179102`.
- **Clinical Nuances & Gotchas**:
  - A standard visual acuity or fundoscopy note performed by a Primary Care Physician does **NOT** meet HEDIS criteria unless documented with specialized digital retinal imaging read by a licensed optometrist/ophthalmologist or certified reading center.

---

### 1.4 Statin Use in Persons with Diabetes (SUPD / SPD)
- **CMS / PQA / HEDIS Measure ID**: `SUPD`
- **Target Population**: Adults aged 40–75 with diabetes and no clinical ASCVD.
- **Numerator Criteria**: Patient filled at least one prescription for a statin medication of appropriate intensity during the measurement year.
- **Qualifying Medications**: Atorvastatin (10–80 mg), Rosuvastatin (5–40 mg), Simvastatin (10–40 mg), Pravastatin (10–80 mg), Lovastatin (20–40 mg), Pitavastatin (1–4 mg).
- **Exclusions**: Rhabdomyolysis, Cirrhosis, Pre-existing End-Stage Liver Disease, Pregnancy, In-vitro fertilization, ESRD on dialysis.

---

## 2. Cardiovascular Health Domain

### 2.1 Controlling High Blood Pressure (CBP)
- **NCQA / HEDIS Measure ID**: `CBP`
- **CMS Star Rating**: C11
- **Target Population**: Patients 18–85 years of age with a diagnosis of Essential Hypertension.
- **Numerator Criteria**:
  - The **most recent** blood pressure reading during the measurement year must be **Adequately Controlled**:
    - **Systolic Blood Pressure < 140 mmHg** AND
    - **Diastolic Blood Pressure < 90 mmHg**.
- **Standard Codes**:
  - CPT II Systolic: `3074F` (< 130 mmHg), `3075F` (130–139 mmHg), `3077F` (>= 140 mmHg).
  - CPT II Diastolic: `3078F` (< 80 mmHg), `3079F` (80–89 mmHg), `3080F` (>= 90 mmHg).
  - LOINC: `8480-6` (Systolic), `8462-4` (Diastolic), `55284-4` (Blood pressure panel).
- **HEDIS Strict Blood Pressure Rules**:
  1. **Multiple Readings on the Same Date**: If multiple BPs are taken on the same date of service (e.g. initial triage BP 148/92, repeat sitting BP at end of visit 128/78), the **lowest systolic and lowest diastolic** (or the final confirmed reading) is used.
  2. **Patient Reported BPs**: Remote patient monitoring (RPM) and patient-reported digital cuff readings are acceptable if documented by a clinician.
  3. **Acute Exclusions**: Blood pressures taken during an Emergency Department visit, urgent care triage, or inpatient acute hospitalization do **NOT** count for outpatient CBP scoring.

---

### 2.2 Statin Therapy for Patients with Cardiovascular Disease (SPC)
- **NCQA / HEDIS Measure ID**: `SPC`
- **Target Population**: Males 21–75 and Females 40–75 with clinical ASCVD (MI, CABG, PCI, Angina, Peripheral Arterial Disease, Stroke/TIA).
- **Numerator Criteria**:
  - **High-Intensity Statin**: Atorvastatin 40–80 mg, Rosuvastatin 20–40 mg.
  - **Moderate-Intensity Statin**: Atorvastatin 10–20 mg, Rosuvastatin 5–10 mg, Simvastatin 20–40 mg, Pravastatin 40–80 mg.

---

## 3. Preventive Cancer Screening Domain

### 3.1 Colorectal Cancer Screening (COL)
- **NCQA / HEDIS Measure ID**: `COL`
- **CMS Star Rating**: C07
- **Target Population**: Adults aged 45–75 years.
- **Numerator Criteria (Any one of the following satisfies compliance)**:
  1. **Screening Colonoscopy**: Within the past **10 years** (Measurement Year + 9 years lookback).
  2. **FIT-DNA Test (e.g. Cologuard)**: Within the past **3 years** (Measurement Year + 2 years lookback).
  3. **Fecal Occult Blood Test (FOBT / FIT)**: Completed during the **measurement year**.
  4. **Flexible Sigmoidoscopy**: Within the past **5 years** (Measurement Year + 4 years lookback).
  5. **CT Colonography (Virtual Colonoscopy)**: Within the past **5 years**.
- **Standard Codes**:
  - CPT Colonoscopy: `45378`, `45380`, `45381`, `45384`, `45385`, `G0105`, `G0121`.
  - CPT FIT-DNA: `81528` (Cologuard).
  - CPT FOBT/FIT: `82270`, `82274`, `G0328`.
  - LOINC: `77353-1` (FIT-DNA), `14563-1`, `27396-1`, `58453-2`.
- **Exclusions**: Total colectomy, colorectal cancer history (shifts to diagnostic/surveillance pathway).

---

### 3.2 Breast Cancer Screening (BCS / BCS-E)
- **NCQA / HEDIS Measure ID**: `BCS` / `BCS-E`
- **CMS Star Rating**: C06
- **Target Population**: Women 40–74 (or 50–74 depending on plan line) with no bilateral mastectomy history.
- **Numerator Criteria**:
  - One or more **screening or diagnostic mammograms** (2D or 3D digital breast tomosynthesis) performed within the **past 27 months** (Measurement year + 1 prior calendar year + 3 months buffer).
- **Standard Codes**:
  - CPT: `77061`, `77062`, `77063`, `77065`, `77066`, `77067` (Screening mammography bilateral).
  - HCPCS: `G0202`.
- **Exclusions**: Bilateral mastectomy or two separate unilateral mastectomies.

---

### 3.3 Cervical Cancer Screening (CCS)
- **NCQA / HEDIS Measure ID**: `CCS`
- **Target Population**: Women 21–64 years.
- **Numerator Criteria**:
  - Women 21–64: Cervical cytology (Pap smear) performed within the past **3 years**.
  - Women 30–64: High-risk Human Papillomavirus (hrHPV) test OR Cytology/hrHPV Co-testing performed within the past **5 years**.
- **Standard Codes**:
  - CPT Pap: `88141`–`88143`, `88147`–`88155`, `88164`–`88167`, `G0123`, `G0124`, `G0143`–`G0148`.
  - CPT hrHPV: `87624`, `87625`, `G0476`.
  - LOINC: `10524-7`, `18500-9`, `21440-3`, `38372-9`, `77379-6`.
- **Exclusions**: Total hysterectomy with removal of cervix.

---

## 4. Care for Older Adults (COA) & Transitions of Care (TRC)

### 4.1 Care for Older Adults (COA)
- **Target Population**: Medicare Advantage and D-SNP members aged 66 and older.
- **Four Core Sub-Measures**:
  1. **Advance Care Planning (`COA-ACP`)**: Documentation of advance directive, living will, healthcare power of attorney, POLST/MOLST, surrogate designation, or surrogate discussion with provider (CPT II `1157F` advance directive in medical record, `1158F` advance care planning discussed).
  2. **Medication Review (`COA-MR`)**: Documented review of all active medications by a prescribing physician, nurse practitioner, physician assistant, or clinical pharmacist (CPT II `1159F` medication list documented and reviewed, `1160F` review with no medications).
  3. **Functional Status Assessment (`COA-FSA`)**: Assessment of at least one core domain: Activities of Daily Living (ADLs: bathing, dressing, eating, transferring, continence, toileting), Instrumental ADLs (IADLs: cooking, finances, driving, meds), cognitive status, or ambulation/mobility (CPT II `1170F`).
  4. **Pain Assessment (`COA-PA`)**: Documented evaluation of pain using a standardized scale (e.g. 0–10 numeric rating scale, Wong-Baker FACES, visual analog) (CPT II `1125F` pain assessment conducted, `1126F` no pain reported).

---

### 4.2 Transitions of Care (TRC) & Medication Reconciliation Post-Discharge (MRP)
- **Target Population**: Adults 18+ discharged from an acute inpatient facility.
- **Four TRC Indicators**:
  1. **Notification of Inpatient Admission**: On the day of admission through the day after admission.
  2. **Receipt of Discharge Information**: On the day of discharge through the day after discharge.
  3. **Patient Engagement After Inpatient Discharge**: Clinical interaction (outpatient visit, telehealth, home visit) within **30 days** of discharge.
  4. **Medication Reconciliation Post-Discharge (`TRC-MRP` / `MRP`)**: Reconciliation of discharge medications against pre-admission regimens performed by a licensed clinical provider (MD/DO/NP/PA/PharmD/RN) within **30 days** of discharge (CPT II `1159F` or CPT `99495`, `99496`).

---

## 5. Behavioral Health & Social Needs

### 5.1 Depression Screening and Follow-Up (DSF / CDF)
- **Target Population**: Patients 12 years and older.
- **Numerator Criteria**:
  - Screened for depression using an age-appropriate standardized tool (PHQ-9, PHQ-2, Geriatric Depression Scale GDS).
  - If positive (e.g. PHQ-9 >= 10), documentation of a follow-up plan on the same date or within 30 days (pharmacotherapy, psychotherapy referral, suicide risk evaluation).
- **LOINC / Standard Codes**: `44249-1` (PHQ-9 score), `55758-7` (PHQ-2 score), `48544-1` (GDS).

---

### 5.2 Social Need Screening and Intervention (SNS-E)
- **Target Population**: All enrolled members.
- **Domains**: Food insecurity, housing instability, transportation barriers, utility insecurity.
- **Standard Codes**: LOINC `96777-8`, `96778-6`, `96779-4`, ICD-10-CM `Z59.0` (Homelessness), `Z59.41` (Food insecurity), `Z59.82` (Transportation insecurity).

---

## 6. General Exclusions across HEDIS Measures

Any measure calculation must check for valid exclusion criteria:
1. **Hospice / Palliative Care**: Hospice enrollment or palliative care services during the measurement year.
2. **Frailty and Advanced Illness**: Members 66+ with advanced illness (e.g. severe dementia, active metastatic cancer) AND severe frailty.
3. **Long-Term Institutional Care**: Living in an institutional long-term care facility (SNF) for >= 90 consecutive days.
