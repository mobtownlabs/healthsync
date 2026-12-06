"""Reference zones for the Labs charts, from published guidelines and named lab reference intervals.

Each analyte (standard name, see labs.ANALYTES) maps to one or more entries:
  unit   units the zones are stated in; charts only shade results in the same units
  sex    "male", "female" or None (applies to both)
  zones  contiguous bands, "min" inclusive and "max" exclusive, "level" one of
         good, warning, serious, critical (drawn with the fixed status palette, always labeled)
  kind   "guideline" (a medical association or government threshold) or
         "lab interval" (a reference laboratory's normal range; no association threshold exists)
  source, url, note

Where a guideline states an inclusive upper limit on integer results ("33 or below"), the zone
max is set one step above so the stated value stays in the zone. A lab's own printed range is
shown alongside in each chart's table; it is the one that applies to that lab's assay.
"""

ADA_2026 = "ADA Standards of Care in Diabetes, 2026"
ADA_URL = "https://pmc.ncbi.nlm.nih.gov/articles/PMC12690183/"
MAYO = "Mayo Clinic Laboratories reference interval"
NCEP_ATP3 = "NCEP Adult Treatment Panel III (NHLBI)"
NCEP_URL = "https://www.nhlbi.nih.gov/files/docs/guidelines/atglance.pdf"

REFERENCES: dict[str, list[dict]] = {
    # ------------------------------------------------------------------ glucose and insulin
    "Hemoglobin A1c": [
        {
            "unit": "%",
            "sex": None,
            "kind": "guideline",
            "zones": [
                {"label": "Normal", "max": 5.7, "level": "good"},
                {"label": "Prediabetes", "min": 5.7, "max": 6.5, "level": "warning"},
                {"label": "Diabetes", "min": 6.5, "level": "critical"},
            ],
            "source": ADA_2026,
            "url": ADA_URL,
            "note": "Diagnosis needs a confirming test; also used by the CDC and NIDDK",
        }
    ],
    "Glucose": [
        {
            "unit": "mg/dL",
            "sex": None,
            "kind": "guideline",
            "zones": [
                {"label": "Normal fasting", "max": 100, "level": "good"},
                {"label": "Prediabetes (fasting)", "min": 100, "max": 126, "level": "warning"},
                {"label": "Diabetes (fasting)", "min": 126, "level": "critical"},
            ],
            "source": ADA_2026,
            "url": ADA_URL,
            "note": "Fasting thresholds (8 hours without calories); a non-fasting draw reads higher",
        }
    ],
    "Fructosamine": [
        {
            "unit": "umol/L",
            "sex": None,
            "kind": "lab interval",
            "zones": [
                {"label": "Below range", "max": 200, "level": "warning"},
                {"label": "Normal", "min": 200, "max": 286, "level": "good"},
                {"label": "High", "min": 286, "level": "serious"},
            ],
            "source": MAYO + " (FRUCT)",
            "url": "https://www.mayocliniclabs.com/test-catalog/overview/81610",
            "note": "No association threshold exists; assays vary between labs",
        }
    ],
    "Insulin": [
        {
            "unit": "uIU/mL",
            "sex": None,
            "kind": "lab interval",
            "zones": [
                {"label": "Below range", "max": 2.6, "level": "warning"},
                {"label": "Normal fasting", "min": 2.6, "max": 25.0, "level": "good"},
                {"label": "High", "min": 25.0, "level": "serious"},
            ],
            "source": MAYO + " (INS)",
            "url": "https://www.mayocliniclabs.com/test-catalog/overview/8664",
            "note": "Fasting, not on insulin; no association threshold exists and assays are not standardized",
        }
    ],
    "C-peptide": [
        {
            "unit": "ng/mL",
            "sex": None,
            "kind": "lab interval",
            "zones": [
                {"label": "Below range", "max": 1.1, "level": "warning"},
                {"label": "Normal fasting", "min": 1.1, "max": 4.5, "level": "good"},
                {"label": "Above range", "min": 4.5, "level": "warning"},
            ],
            "source": MAYO + " (CPR)",
            "url": "https://www.mayocliniclabs.com/test-catalog/overview/8804",
            "note": "Fasting; read with the glucose drawn at the same time. MedlinePlus gives 0.3 to 3.3",
        }
    ],
    # ------------------------------------------------------------------ liver and kidney
    "ALT": [
        {
            "unit": "U/L",
            "sex": "male",
            "kind": "guideline",
            "zones": [
                {"label": "Healthy (33 or below)", "max": 34, "level": "good"},
                {"label": "Borderline", "min": 34, "max": 66, "level": "warning"},
                {"label": "Mild elevation", "min": 66, "max": 165, "level": "serious"},
                {"label": "Moderate or severe", "min": 165, "level": "critical"},
            ],
            "source": "American College of Gastroenterology guideline, 2017",
            "url": "https://pubmed.ncbi.nlm.nih.gov/27995906/",
            "note": "ACG healthy ALT is 29 to 33 for men; grades are multiples of that limit. Many labs print a higher limit",
        },
        {
            "unit": "U/L",
            "sex": "female",
            "kind": "guideline",
            "zones": [
                {"label": "Healthy (25 or below)", "max": 26, "level": "good"},
                {"label": "Borderline", "min": 26, "max": 50, "level": "warning"},
                {"label": "Mild elevation", "min": 50, "max": 125, "level": "serious"},
                {"label": "Moderate or severe", "min": 125, "level": "critical"},
            ],
            "source": "American College of Gastroenterology guideline, 2017",
            "url": "https://pubmed.ncbi.nlm.nih.gov/27995906/",
            "note": "ACG healthy ALT is 19 to 25 for women; grades are multiples of that limit",
        },
    ],
    "AST": [
        {
            "unit": "U/L",
            "sex": None,
            "kind": "lab interval",
            "zones": [
                {"label": "Normal", "max": 34, "level": "good"},
                {"label": "Borderline", "min": 34, "max": 66, "level": "warning"},
                {"label": "Mild elevation", "min": 66, "max": 165, "level": "serious"},
                {"label": "Moderate or severe", "min": 165, "level": "critical"},
            ],
            "source": "MedlinePlus (NIH), with ACG 2017 grading",
            "url": "https://medlineplus.gov/ency/article/003472.htm",
            "note": "No association threshold exists; exercise and muscle injury raise AST",
        }
    ],
    "CK": [
        {
            "unit": "U/L",
            "sex": "male",
            "kind": "lab interval",
            "zones": [
                {"label": "Normal", "max": 309, "level": "good"},
                {"label": "High", "min": 309, "level": "warning"},
            ],
            "source": MAYO + " (CK)",
            "url": "https://www.mayocliniclabs.com/test-catalog/overview/8336",
            "note": "Hard exercise raises CK for days; no association threshold exists",
        },
        {
            "unit": "U/L",
            "sex": "female",
            "kind": "lab interval",
            "zones": [
                {"label": "Normal", "max": 193, "level": "good"},
                {"label": "High", "min": 193, "level": "warning"},
            ],
            "source": MAYO + " (CK)",
            "url": "https://www.mayocliniclabs.com/test-catalog/overview/8336",
            "note": "Hard exercise raises CK for days; no association threshold exists",
        },
    ],
    "Creatinine": [
        {
            "unit": "mg/dL",
            "sex": "male",
            "kind": "lab interval",
            "zones": [
                {"label": "Below range", "max": 0.7, "level": "warning"},
                {"label": "Normal", "min": 0.7, "max": 1.31, "level": "good"},
                {"label": "High", "min": 1.31, "level": "serious"},
            ],
            "source": "MedlinePlus (NIH)",
            "url": "https://medlineplus.gov/ency/article/003475.htm",
            "note": "Depends on muscle mass; eGFR is the measure used for kidney staging",
        },
        {
            "unit": "mg/dL",
            "sex": "female",
            "kind": "lab interval",
            "zones": [
                {"label": "Below range", "max": 0.5, "level": "warning"},
                {"label": "Normal", "min": 0.5, "max": 0.96, "level": "good"},
                {"label": "High", "min": 0.96, "level": "serious"},
            ],
            "source": "MedlinePlus (NIH)",
            "url": "https://medlineplus.gov/ency/article/003475.htm",
            "note": "Depends on muscle mass; eGFR is the measure used for kidney staging",
        },
    ],
    "eGFR": [
        {
            "unit": "mL/min/1.73m2",
            "sex": None,
            "kind": "guideline",
            "zones": [
                {"label": "G4 to G5, severely decreased", "max": 30, "level": "critical"},
                {"label": "G3, moderately decreased", "min": 30, "max": 60, "level": "serious"},
                {"label": "G2, mildly decreased", "min": 60, "max": 90, "level": "warning"},
                {"label": "G1, normal", "min": 90, "level": "good"},
            ],
            "source": "KDIGO 2024 chronic kidney disease guideline",
            "url": "https://kdigo.org/wp-content/uploads/2024/03/KDIGO-2024-CKD-Guideline.pdf",
            "note": "G2 alone is not kidney disease without other signs of kidney damage",
        }
    ],
    # ------------------------------------------------------------------ lipids
    "LDL cholesterol": [
        {
            "unit": "mg/dL",
            "sex": None,
            "kind": "guideline",
            "zones": [
                {"label": "Optimal", "max": 100, "level": "good"},
                {"label": "Near optimal", "min": 100, "max": 130, "level": "warning"},
                {"label": "Borderline high", "min": 130, "max": 160, "level": "warning"},
                {"label": "High", "min": 160, "max": 190, "level": "serious"},
                {"label": "Very high", "min": 190, "level": "critical"},
            ],
            "source": NCEP_ATP3,
            "url": NCEP_URL,
            "note": "Screening bands for adults; the 2026 ACC/AHA guideline sets lower goals (70 or 55) for higher-risk people",
        }
    ],
    "Total cholesterol": [
        {
            "unit": "mg/dL",
            "sex": None,
            "kind": "guideline",
            "zones": [
                {"label": "Desirable", "max": 200, "level": "good"},
                {"label": "Borderline high", "min": 200, "max": 240, "level": "warning"},
                {"label": "High", "min": 240, "level": "serious"},
            ],
            "source": NCEP_ATP3,
            "url": NCEP_URL,
            "note": "",
        }
    ],
    "HDL cholesterol": [
        {
            "unit": "mg/dL",
            "sex": "male",
            "kind": "guideline",
            "zones": [
                {"label": "Low", "max": 40, "level": "serious"},
                {"label": "Normal", "min": 40, "max": 60, "level": "good"},
                {"label": "High, protective", "min": 60, "level": "good"},
            ],
            "source": NCEP_ATP3 + "; MedlinePlus",
            "url": "https://medlineplus.gov/lab-tests/cholesterol-levels/",
            "note": "There is no treatment target for raising HDL",
        },
        {
            "unit": "mg/dL",
            "sex": "female",
            "kind": "guideline",
            "zones": [
                {"label": "Low", "max": 50, "level": "serious"},
                {"label": "Normal", "min": 50, "max": 60, "level": "good"},
                {"label": "High, protective", "min": 60, "level": "good"},
            ],
            "source": "National Lipid Association 2015; MedlinePlus; CDC",
            "url": "https://medlineplus.gov/lab-tests/cholesterol-levels/",
            "note": "There is no treatment target for raising HDL",
        },
    ],
    "Non-HDL cholesterol": [
        {
            "unit": "mg/dL",
            "sex": None,
            "kind": "guideline",
            "zones": [
                {"label": "Desirable", "max": 130, "level": "good"},
                {"label": "Above desirable", "min": 130, "max": 160, "level": "warning"},
                {"label": "Borderline high", "min": 160, "max": 190, "level": "warning"},
                {"label": "High", "min": 190, "max": 220, "level": "serious"},
                {"label": "Very high", "min": 220, "level": "critical"},
            ],
            "source": "National Lipid Association recommendations, 2015",
            "url": "https://www.lipid.org/",
            "note": "Total cholesterol minus HDL; the 2026 ACC/AHA goals are 130, 100 or 85 depending on risk",
        }
    ],
    "Triglycerides": [
        {
            "unit": "mg/dL",
            "sex": None,
            "kind": "guideline",
            "zones": [
                {"label": "Normal", "max": 150, "level": "good"},
                {"label": "Borderline high", "min": 150, "max": 200, "level": "warning"},
                {"label": "High", "min": 200, "max": 500, "level": "serious"},
                {"label": "Very high", "min": 500, "level": "critical"},
            ],
            "source": NCEP_ATP3,
            "url": NCEP_URL,
            "note": "Fasting bands; a non-fasting draw reads higher (2026 ACC/AHA uses 175 for non-fasting)",
        }
    ],
    "Apolipoprotein B": [
        {
            "unit": "mg/dL",
            "sex": None,
            "kind": "guideline",
            "zones": [
                {"label": "Desirable", "max": 90, "level": "good"},
                {"label": "Above desirable", "min": 90, "max": 120, "level": "warning"},
                {"label": "Risk enhancer", "min": 120, "level": "serious"},
            ],
            "source": "2026 ACC/AHA dyslipidemia guideline",
            "url": "https://www.acc.org/Latest-in-Cardiology/Journal-Scans/2026/03/13/15/20/ACC-AHA-Release-New-Clinical-Guideline-For-Managing-Dyslipidemia",
            "note": "Bands built from the guideline's goal (under 90) and risk-enhancer (120 or more) cutoffs; higher-risk goals are 70 or 55",
        }
    ],
    "Lipoprotein(a)": [
        {
            "unit": "nmol/L",
            "sex": None,
            "kind": "guideline",
            "zones": [
                {"label": "Low risk", "max": 75, "level": "good"},
                {"label": "Intermediate", "min": 75, "max": 125, "level": "warning"},
                {"label": "High risk", "min": 125, "max": 250, "level": "serious"},
                {"label": "Very high risk", "min": 250, "level": "critical"},
            ],
            "source": "National Lipid Association 2024; European Atherosclerosis Society 2022",
            "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC9639807/",
            "note": "Largely genetic; measured once in adulthood. Never converted to mg/dL with a fixed factor",
        },
        {
            "unit": "mg/dL",
            "sex": None,
            "kind": "guideline",
            "zones": [
                {"label": "Low risk", "max": 30, "level": "good"},
                {"label": "Intermediate", "min": 30, "max": 50, "level": "warning"},
                {"label": "High risk", "min": 50, "max": 100, "level": "serious"},
                {"label": "Very high risk", "min": 100, "level": "critical"},
            ],
            "source": "National Lipid Association 2024; European Atherosclerosis Society 2022",
            "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC9639807/",
            "note": "Largely genetic; measured once in adulthood. Never converted to nmol/L with a fixed factor",
        },
    ],
    # ------------------------------------------------------------------ hormones
    "Testosterone, total": [
        {
            "unit": "ng/dL",
            "sex": "male",
            "kind": "guideline",
            "zones": [
                {"label": "Low", "max": 264, "level": "serious"},
                {"label": "Borderline", "min": 264, "max": 300, "level": "warning"},
                {"label": "Normal", "min": 300, "max": 917, "level": "good"},
                {"label": "Above reference", "min": 917, "level": "warning"},
            ],
            "source": "American Urological Association 2018; Endocrine Society 2018",
            "url": "https://academic.oup.com/jcem/article/103/5/1715/4939465",
            "note": "AUA cut-off is under 300 and the Endocrine Society range is 264 to 916; both call for two early-morning fasting draws",
        },
        {
            "unit": "ng/dL",
            "sex": "female",
            "kind": "lab interval",
            "zones": [
                {"label": "Below range", "max": 8.4, "level": "warning"},
                {"label": "Normal", "min": 8.4, "max": 48.2, "level": "good"},
                {"label": "Above range", "min": 48.2, "level": "warning"},
            ],
            "source": "MedlinePlus (NIH)",
            "url": "https://medlineplus.gov/ency/article/003707.htm",
            "note": "Ages 17 to 50; no association threshold exists for women",
        },
    ],
    "TSH": [
        {
            "unit": "mIU/L",
            "sex": None,
            "kind": "guideline",
            "zones": [
                {"label": "Suppressed", "max": 0.1, "level": "serious"},
                {"label": "Low", "min": 0.1, "max": 0.45, "level": "warning"},
                {"label": "Normal", "min": 0.45, "max": 4.13, "level": "good"},
                {"label": "Mildly elevated", "min": 4.13, "max": 10, "level": "warning"},
                {"label": "High", "min": 10, "level": "serious"},
            ],
            "source": "AACE/ATA hypothyroidism guideline, 2012",
            "url": "https://www.thyroid.org/thyroidguidelines/file/thy.2012.0205.pdf",
            "note": "The guideline prefers the lab's own range; the normal top rises with age",
        }
    ],
    "PSA, total": [
        {
            "unit": "ng/mL",
            "sex": "male",
            "kind": "guideline",
            "zones": [
                {"label": "Below the common 4.0 threshold", "max": 4.0, "level": "good"},
                {"label": "At or above 4.0", "min": 4.0, "level": "serious"},
            ],
            "source": "National Cancer Institute PSA fact sheet, 2025",
            "url": "https://www.cancer.gov/types/prostate/psa-fact-sheet",
            "note": "No single safe cut-off exists; the AUA uses age-specific thresholds (2.5 in your 40s, 3.5 in your 50s)",
        }
    ],
    "ACTH": [
        {
            "unit": "pg/mL",
            "sex": None,
            "kind": "lab interval",
            "zones": [
                {"label": "Below range", "max": 9, "level": "warning"},
                {"label": "Normal morning", "min": 9, "max": 53, "level": "good"},
                {"label": "Above range", "min": 53, "level": "warning"},
            ],
            "source": "MedlinePlus (NIH)",
            "url": "https://medlineplus.gov/ency/article/003695.htm",
            "note": "Early-morning draw only; read with cortisol",
        }
    ],
    # ------------------------------------------------------------------ vitamins, iron, inflammation
    "Vitamin D, 25-OH": [
        {
            "unit": "ng/mL",
            "sex": None,
            "kind": "guideline",
            "zones": [
                {"label": "Deficient", "max": 12, "level": "serious"},
                {"label": "Inadequate", "min": 12, "max": 20, "level": "warning"},
                {"label": "Adequate", "min": 20, "max": 50, "level": "good"},
                {"label": "High", "min": 50, "max": 60, "level": "warning"},
                {"label": "Very high", "min": 60, "level": "serious"},
            ],
            "source": "NIH Office of Dietary Supplements (Food and Nutrition Board)",
            "url": "https://ods.od.nih.gov/factsheets/VitaminD-HealthProfessional/",
            "note": "The Endocrine Society (2024) no longer endorses a 30 ng/mL target",
        }
    ],
    "Vitamin B12": [
        {
            "unit": "pg/mL",
            "sex": None,
            "kind": "guideline",
            "zones": [
                {"label": "Deficient", "max": 150, "level": "serious"},
                {"label": "Borderline, check MMA", "min": 150, "max": 400, "level": "warning"},
                {"label": "Adequate", "min": 400, "level": "good"},
            ],
            "source": "NIH Office of Dietary Supplements",
            "url": "https://ods.od.nih.gov/factsheets/VitaminB12-HealthProfessional/",
            "note": "Between 150 and 399, a methylmalonic acid (MMA) test shows whether it is a true deficiency",
        }
    ],
    "Folate": [
        {
            "unit": "ng/mL",
            "sex": None,
            "kind": "guideline",
            "zones": [
                {"label": "Low", "max": 3, "level": "serious"},
                {"label": "Adequate", "min": 3, "level": "good"},
            ],
            "source": "NIH Office of Dietary Supplements",
            "url": "https://ods.od.nih.gov/factsheets/Folate-HealthProfessional/",
            "note": "Serum folate reflects recent intake",
        }
    ],
    "Ferritin": [
        {
            "unit": "ng/mL",
            "sex": "male",
            "kind": "guideline",
            "zones": [
                {"label": "Iron deficient", "max": 15, "level": "serious"},
                {"label": "Low stores", "min": 15, "max": 30, "level": "warning"},
                {"label": "Normal", "min": 30, "max": 200, "level": "good"},
                {"label": "Elevated", "min": 200, "level": "warning"},
            ],
            "source": "WHO ferritin guideline, 2020; MedlinePlus",
            "url": "https://www.who.int/tools/elena/interventions/ferritin-concentrations",
            "note": "Above 200, WHO says to look further for iron overload; ferritin alone does not show it",
        },
        {
            "unit": "ng/mL",
            "sex": "female",
            "kind": "guideline",
            "zones": [
                {"label": "Iron deficient", "max": 15, "level": "serious"},
                {"label": "Normal", "min": 15, "max": 150, "level": "good"},
                {"label": "Elevated", "min": 150, "level": "warning"},
            ],
            "source": "WHO ferritin guideline, 2020; MedlinePlus",
            "url": "https://www.who.int/tools/elena/interventions/ferritin-concentrations",
            "note": "The overload threshold is 150 while menstruating and 200 after",
        },
    ],
    "hs-CRP": [
        {
            "unit": "mg/L",
            "sex": None,
            "kind": "guideline",
            "zones": [
                {"label": "Lower risk", "max": 1, "level": "good"},
                {"label": "Average risk", "min": 1, "max": 3, "level": "warning"},
                {"label": "Higher risk", "min": 3, "max": 10, "level": "serious"},
                {"label": "Acute inflammation, repeat", "min": 10, "level": "critical"},
            ],
            "source": "AHA/CDC scientific statement, 2003",
            "url": "https://www.ahajournals.org/doi/10.1161/01.CIR.0000052939.59093.45",
            "note": "Cardiovascular risk bands; average two tests about two weeks apart",
        }
    ],
}
