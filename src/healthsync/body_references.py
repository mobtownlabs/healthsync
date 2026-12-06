"""Healthy-range zones for the Body and fitness and Glucose charts, from published sources.

Zones depend on age, sex and height where the source does, so `zones_for(metric, settings)`
builds them for the owner. Each result has "zones" (min inclusive, max exclusive, level good,
warning, serious or critical), "source", "url" and "note". Severity levels are this app's
mapping; the sources define the categories and numbers. Metrics without a published range have
no entry and are drawn as trends.
"""

from __future__ import annotations

from typing import Any

# ---------------------------------------------------------------- body weight
BMI_ZONES = [
    {"label": "Underweight", "max": 18.5, "level": "warning"},
    {"label": "Healthy weight", "min": 18.5, "max": 25, "level": "good"},
    {"label": "Overweight", "min": 25, "max": 30, "level": "warning"},
    {"label": "Obesity class 1", "min": 30, "max": 35, "level": "serious"},
    {"label": "Obesity class 2", "min": 35, "max": 40, "level": "serious"},
    {"label": "Obesity class 3", "min": 40, "level": "critical"},
]
BMI_SOURCE = "CDC adult BMI categories, 2024; NHLBI"
BMI_URL = "https://www.cdc.gov/bmi/adult-calculator/bmi-categories.html"
BMI_NOTE = "BMI does not separate muscle from fat; the 2025 Lancet Commission advises confirming with waist or body fat"

# ---------------------------------------------------------------- VO2 max (Garmin / Cooper Institute)
# Lower bounds of Fair, Good, Excellent, Superior (40th, 60th, 80th, 95th percentiles).
VO2_BANDS = {
    "male": {20: (41.7, 45.4, 51.1, 55.4), 30: (40.5, 44.0, 48.3, 54.0), 40: (38.5, 42.4, 46.4, 52.5),
             50: (35.6, 39.2, 43.4, 48.9), 60: (32.3, 35.5, 39.5, 45.7), 70: (29.4, 32.3, 36.7, 42.1)},
    "female": {20: (36.1, 39.5, 43.9, 49.6), 30: (34.4, 37.8, 42.4, 47.4), 40: (33.0, 36.3, 39.7, 45.3),
               50: (30.1, 33.0, 36.7, 41.1), 60: (27.5, 30.0, 33.0, 37.8), 70: (25.9, 28.1, 30.9, 36.7)},
}
VO2_URL = "https://www8.garmin.com/manuals/webhelp/epix/EN-GB/GUID-1FBCCD9E-19E1-4E4C-BD60-1793B5B97EB3.html"

# ---------------------------------------------------------------- body fat (Gallagher et al. 2000, Table 4)
# Upper bounds of Low, Healthy and Overweight-equivalent; above is Obese-equivalent.
BODY_FAT = {
    "male": {20: (8, 20, 25), 40: (11, 22, 28), 60: (13, 25, 30)},
    "female": {20: (21, 33, 39), 40: (23, 34, 40), 60: (24, 36, 42)},
}

# ---------------------------------------------------------------- overnight resting HR and HRV
# Lowest overnight HR: top of the "good" band by decade (about the 75th percentile of Oura's
# population means); 70 and 85 bpm match daytime 80 and 95+ after the overnight offset.
LOWEST_HR_GOOD_MAX = {
    "male": {10: 57, 20: 57, 30: 59, 40: 61, 50: 62, 60: 61, 70: 61},
    "female": {10: 63, 20: 63, 30: 64, 40: 65, 50: 65, 60: 64, 70: 64},
}
# Overnight RMSSD: (2.5th, 10th, 25th percentile) by decade, from the Fitbit population study.
HRV_PCT = {
    "male": {10: (20, 29, 40), 20: (20, 29, 40), 30: (15, 22, 30), 40: (12, 17, 25), 50: (10, 15, 21), 60: (10, 14, 20), 70: (10, 14, 20)},
    "female": {10: (18, 26, 34), 20: (18, 26, 34), 30: (15, 21, 28), 40: (12, 17, 24), 50: (10, 15, 21), 60: (10, 14, 21), 70: (10, 14, 21)},
}

# ---------------------------------------------------------------- sleep (NSF 2015, by age)
SLEEP = {
    (18, 26): [(6, "Not recommended", "serious"), (7, "May be appropriate", "warning"), (9.5, "Recommended", "good"),
               (11.5, "May be appropriate", "warning"), (None, "Not recommended", "serious")],
    (26, 65): [(6, "Not recommended", "serious"), (7, "May be appropriate", "warning"), (9.5, "Recommended", "good"),
               (10.5, "May be appropriate", "warning"), (None, "Not recommended", "serious")],
    (65, 200): [(5, "Not recommended", "serious"), (7, "May be appropriate", "warning"), (8.5, "Recommended", "good"),
                (9.5, "May be appropriate", "warning"), (None, "Not recommended", "serious")],
}

# ---------------------------------------------------------------- blood pressure (2025 AHA/ACC)
BP_SOURCE = "2025 AHA/ACC high blood pressure guideline (categories unchanged from 2017); AHA; NHLBI for low"
BP_URL = "https://www.heart.org/en/health-topics/high-blood-pressure/understanding-blood-pressure-readings"

# ---------------------------------------------------------------- glucose (CGM, people without diabetes)
FRAMINGHAM = "Framingham CGM study (Spartano et al., JCEM 2025)"
FRAMINGHAM_URL = "https://academic.oup.com/jcem/article/110/4/1128/7754867"
SHAH_URL = "https://academic.oup.com/jcem/article/104/10/4356/5479355"


def _bands(edges: list[tuple[float | None, str, str]]) -> list[dict]:
    """[(upper bound or None, label, level), ...] from lowest to highest -> zone dicts."""
    zones, low = [], None
    for high, label, level in edges:
        z: dict[str, Any] = {"label": label, "level": level}
        if low is not None:
            z["min"] = low
        if high is not None:
            z["max"] = high
        zones.append(z)
        low = high
    return zones


def _decade(age: int | None) -> int | None:
    if age is None or age < 20:
        return None
    return min(70, age // 10 * 10)


def zones_for(metric: str, settings) -> dict | None:
    """Zones for one chart metric, personalised by the owner's age, sex and height settings."""
    age, sex = settings.age, (settings.sex or "").lower()
    height_in = settings.height_cm / 2.54 if settings.height_cm else None

    if metric == "bmi":
        return {"zones": BMI_ZONES, "source": BMI_SOURCE, "url": BMI_URL, "note": BMI_NOTE}

    if metric == "weight_lb":
        if not height_in:
            return None
        lb = lambda bmi: round(bmi * height_in**2 / 703, 1)  # noqa: E731  (CDC formula, rearranged)
        zones = [dict(z) for z in BMI_ZONES]
        for z in zones:
            for k in ("min", "max"):
                if k in z:
                    z[k] = lb(z[k])
        ft, inch = divmod(round(height_in), 12)
        return {
            "zones": zones,
            "source": BMI_SOURCE,
            "url": BMI_URL,
            "note": f"Weight bands for a height of {ft} ft {inch} in, from the BMI categories. {BMI_NOTE}",
        }

    if metric == "body_fat_pct":
        if age is None or age < 18 or sex not in BODY_FAT:
            return None
        band = 20 if age < 40 else 40 if age < 60 else 60
        low, healthy, over = BODY_FAT[sex][band]
        return {
            "zones": _bands([(low, "Low", "warning"), (healthy, "Healthy", "good"),
                             (over, "Overweight-equivalent", "warning"), (None, "Obese-equivalent", "serious")]),
            "source": "Gallagher et al., Am J Clin Nutr 2000 (healthy body fat ranges)",
            "url": "https://pubmed.ncbi.nlm.nih.gov/10966886/",
            "note": f"Ranges for {sex} aged {band} to {band + 19}, matched to BMI 18.5, 25 and 30. The authors call them "
            "provisional, and a bioimpedance scale can read several points off a lab measurement",
        }

    if metric == "vo2max":
        dec = _decade(age)
        if dec is None or sex not in VO2_BANDS:
            return None
        fair, good, excellent, superior = VO2_BANDS[sex][dec]
        label = f"{dec}+" if dec == 70 else f"{dec} to {dec + 9}"
        return {
            "zones": _bands([(fair, "Poor", "serious"), (good, "Fair", "warning"), (excellent, "Good", "good"),
                             (superior, "Excellent", "good"), (None, "Superior", "good")]),
            "source": "Garmin VO2 max ratings (Cooper Institute data)",
            "url": VO2_URL,
            "note": f"Bands for {sex} aged {label}, the same ratings the watch shows. Low fitness carries a mortality risk "
            "similar to smoking (Mandsager et al., JAMA Netw Open 2018)",
        }

    if metric == "lowest_hr":
        if age is None or age < 18 or sex not in LOWEST_HR_GOOD_MAX:
            return None
        dec = min(70, age // 10 * 10)
        good_max = LOWEST_HR_GOOD_MAX[sex][dec]
        return {
            "zones": _bands([(40, "Very low, fine if fit and well", "warning"), (good_max, "Typical or better", "good"),
                             (70, "Above typical", "warning"), (85, "High", "serious"), (None, "Very high", "critical")]),
            "source": "Oura population data, 2026; Fenland study 2023; resting heart rate meta-analysis (Zhang et al., CMAJ 2016)",
            "url": "https://ouraring.com/blog/average-resting-heart-rate/",
            "note": f"For the lowest heart rate in sleep, which runs about 10 bpm below a daytime resting rate. Typical band for "
            f"{sex} aged {dec}s. Each 10 bpm higher resting rate carries about 9% higher mortality (Zhang 2016)",
        }

    if metric == "hrv":
        if age is None or age < 18 or sex not in HRV_PCT:
            return None
        dec = min(70, age // 10 * 10)
        p2, p10, p25 = HRV_PCT[sex][dec]
        return {
            "zones": _bands([(p2, "Lowest 2.5% for age", "critical"), (p10, "Lowest 10% for age", "serious"),
                             (p25, "Below typical for age", "warning"), (None, "Typical or higher for age", "good")]),
            "source": "Fitbit population HRV study (Natarajan et al., Lancet Digital Health 2020); Oura population data",
            "url": "https://doi.org/10.1016/S2589-7500(20)30246-6",
            "note": f"Percentiles for {sex} in their {dec}s. No medical body sets HRV thresholds; these show how you compare "
            "with people your age, and your own trend matters more",
        }

    if metric == "sleep_hours":
        if age is None or age < 18:
            return None
        for (lo, hi), edges in SLEEP.items():
            if lo <= age < hi:
                return {
                    "zones": _bands(edges),
                    "source": "National Sleep Foundation recommendations, 2015; AASM/SRS consensus, 2015",
                    "url": "https://doi.org/10.1016/j.sleh.2014.12.010",
                    "note": f"Ages {lo} to {hi - 1 if hi < 200 else '+'}: 7 to 9 hours recommended. Bands between whole hours split at the half hour",
                }
        return None

    if metric == "training_hours":
        return {
            "zones": _bands([(2.5, "Below the guideline", "warning"), (5, "Meets the guideline", "good"),
                             (None, "Additional benefits", "good")]),
            "source": "HHS Physical Activity Guidelines for Americans, 2nd edition, 2018; WHO 2020",
            "url": "https://odphp.health.gov/sites/default/files/2019-09/Physical_Activity_Guidelines_2nd_edition.pdf",
            "note": "150 to 300 minutes of moderate activity a week (a vigorous minute counts double). This chart counts "
            "recorded workouts only, so everyday walking is not included",
        }

    if metric == "steps":
        good_from = 6000 if (age or 0) >= 60 else 8000
        return {
            "zones": _bands([(4000, "Very low", "critical"), (5000, "Sedentary", "serious"),
                             (good_from, "Below the benefit plateau", "warning"), (None, "At or above the plateau", "good")]),
            "source": "Paluch et al., Lancet Public Health 2022 (step counts and mortality, 15 cohorts); Ding et al., 2025; Tudor-Locke 2004",
            "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC9289978/",
            "note": ("Mortality benefit levels off around 8,000 to 10,000 steps under 60 (6,000 to 8,000 from 60). " if good_from == 8000
                     else "Mortality benefit levels off around 6,000 to 8,000 steps from age 60. ")
            + "No official step target exists yet; the 4,000 line is this app's choice",
        }

    if metric == "intensity_minutes":
        return {
            "zones": _bands([(30, "Near inactive", "critical"), (75, "Well below the minimum", "serious"),
                             (150, "Below the guideline", "warning"), (None, "Meets the guideline", "good")]),
            "source": "HHS Physical Activity Guidelines, 2nd edition, 2018; WHO 2020; Arem et al., JAMA Intern Med 2015",
            "url": "https://odphp.health.gov/sites/default/files/2019-10/PAG_ExecutiveSummary.pdf",
            "note": "150 minutes a week meets the guideline and 300 brings more benefit; benefit keeps rising to about 3 to 5 "
            "times the minimum with no harm at 10 times (Arem 2015). The 30 and 75 lines are this app's choice",
        }

    if metric == "spo2":
        return {
            "zones": _bands([(88, "Very low", "critical"), (90, "Low (hypoxemia)", "serious"),
                             (94, "Borderline", "warning"), (None, "Normal", "good")]),
            "source": "Gries & Brooks, Chest 1996 (normal oxygen during sleep); Oura; Cleveland Clinic; CMS sleep oxygen rule",
            "url": "https://pubmed.ncbi.nlm.nih.gov/8989066/",
            "note": "Healthy adults' overnight median is about 96.5%, and 94% is roughly the bottom 5%. Below 90% is "
            "hypoxemia and 88% is the Medicare threshold for oxygen during sleep. Follow the trend; single nights vary",
        }

    if metric == "bdi":
        return {
            "zones": _bands([(5, "Normal", "good"), (15, "Mild", "warning"), (30, "Moderate", "serious"), (None, "Severe", "critical")]),
            "source": "Oura breathing disturbance bands, 2026 (same numbers as the AASM apnea-hypopnea index)",
            "url": "https://ouraring.com/blog/how-essence-healthcare-uses-oura/",
            "note": "Estimated events per hour of sleep. Oura calls it a wellness signal, not a diagnosis; a sustained "
            "value of 15 or more is worth a sleep study",
        }

    if metric == "deep_pct":
        return {
            "zones": _bands([(5, "Very low", "critical"), (8, "Low", "serious"), (13, "Below typical", "warning"),
                             (None, "Typical", "good")]),
            "source": "Oura sleep stage guidance, 2026; Ohayon et al., Sleep 2004 (sleep norms meta-analysis); Altini & Kinnunen 2021",
            "url": "https://support.ouraring.com/hc/en-us/articles/4403155260307",
            "note": "Adults average 13 to 23% deep sleep, falling about 2 points a decade and lower in men. The ring's stage "
            "estimates are about 79% accurate against a sleep lab, so the lower bands are gentle and this app's choice",
        }

    if metric == "rem_pct":
        return {
            "zones": _bands([(5, "Very low", "critical"), (10, "Low", "serious"), (15, "Below typical", "warning"),
                             (None, "Typical", "good")]),
            "source": "Oura sleep stage guidance, 2026; Mitterling et al., Sleep 2015; Ohayon et al., Sleep 2004",
            "url": "https://support.ouraring.com/hc/en-us/articles/360057792293",
            "note": "Adults average 20 to 25% REM. Alcohol and short nights reduce it. Ring stage estimates carry error, "
            "so read the weekly trend; the lower bands are this app's choice",
        }

    if metric == "systolic":
        return {
            "zones": _bands([(90, "Low", "warning"), (120, "Normal", "good"), (130, "Elevated", "warning"),
                             (140, "Stage 1 hypertension", "warning"), (181, "Stage 2 hypertension", "serious"),
                             (None, "Severe, above 180", "critical")]),
            "source": BP_SOURCE,
            "url": BP_URL,
            "note": "Office-measured categories; the higher of the systolic and diastolic category applies",
        }
    if metric == "diastolic":
        return {
            "zones": _bands([(60, "Low", "warning"), (80, "Normal", "good"), (90, "Stage 1 hypertension", "warning"),
                             (121, "Stage 2 hypertension", "serious"), (None, "Severe, above 120", "critical")]),
            "source": BP_SOURCE,
            "url": BP_URL,
            "note": "Office-measured categories; the higher of the systolic and diastolic category applies",
        }

    # ------------------------------------------------------------ glucose (CGM)
    if metric == "glucose_level":
        return {
            "zones": _bands([(54, "Very low", "critical"), (70, "Low", "warning"), (140, "Healthy range", "good"),
                             (180, "Above healthy", "warning"), (250, "High", "serious"), (None, "Very high", "critical")]),
            "source": "Dexcom Stelo range for prediabetes (70 to 140); International Consensus on Time in Range, 2019",
            "url": "https://www.stelo.com/en-us/faqs/using-stelo/what-is-custom-target-glucose-range-where-to-customize-it",
            "note": "The 54, 180 and 250 thresholds come from the consensus, which was written for people with diabetes",
        }
    if metric == "mean_glucose":
        return {
            "zones": _bands([(70, "Low", "serious"), (115, "Typical without diabetes", "good"),
                             (133, "Typical of prediabetes", "warning"), (154, "Diabetes range", "serious"),
                             (None, "Above the A1c 7% goal", "critical")]),
            "source": FRAMINGHAM + "; GMI formula, Bergenstal et al. 2018",
            "url": FRAMINGHAM_URL,
            "note": "Framingham means: 114.5 without diabetes, 123.1 with prediabetes. 133 and 154 are the means for GMI 6.5% "
            "and 7%. The bands are this app's reading of those studies",
        }
    if metric == "gmi":
        return {
            "zones": _bands([(6.0, "Typical without diabetes", "good"), (6.5, "Elevated", "warning"),
                             (7.0, "Diabetes-range equivalent", "serious"), (None, "Above the A1c 7% goal", "critical")]),
            "source": "GMI, Bergenstal et al., Diabetes Care 2018; " + FRAMINGHAM,
            "url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC6196826/",
            "note": "GMI reads higher than lab A1c in people without diabetes (about 6.05% in Framingham's normal group), "
            "so the A1c 5.7% line is not used",
        }
    if metric == "tir_pct":
        return {
            "zones": _bands([(50, "Very low", "critical"), (70, "Low", "serious"), (85, "Typical of prediabetes", "warning"),
                             (None, "Typical without diabetes", "good")]),
            "source": FRAMINGHAM + "; Shah et al., JCEM 2019",
            "url": FRAMINGHAM_URL,
            "note": "Time in 70 to 140: 86.8% without diabetes and 76.9% with prediabetes (Framingham), 96% in younger "
            "healthy adults (Shah). The bands are this app's reading of those studies",
        }
    if metric == "cv_pct":
        return {
            "zones": _bands([(25, "Stable", "good"), (36, "Elevated variability", "warning"), (None, "Unstable", "serious")]),
            "source": "Shah et al., JCEM 2019; International Consensus on Time in Range, 2019",
            "url": SHAH_URL,
            "note": "Healthy adults average 17%; the consensus ceiling is 36%. The 25% split is this app's choice",
        }
    if metric == "overnight_median":
        return {
            "zones": _bands([(54, "Very low", "critical"), (70, "Low", "warning"), (100, "Healthy", "good"),
                             (126, "Elevated, prediabetes-like", "warning"), (180, "Diabetes-like", "serious"),
                             (None, "High", "critical")]),
            "source": "Shah et al., JCEM 2019 (overnight mean 98); ADA fasting thresholds",
            "url": SHAH_URL,
            "note": "100 and 126 are lab fasting-glucose thresholds applied to overnight CGM readings; lows overnight are "
            "often from lying on the sensor",
        }
    return None
