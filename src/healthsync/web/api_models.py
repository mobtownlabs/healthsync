"""What the health data endpoints of the JSON API answer with, as pydantic models.

They describe what queries.py returns and change nothing. The server sends the plain query result,
and these only fill the OpenAPI document, from which the app's typed client is made.
tests/test_api_models.py fails when a query and its model differ.

Two kinds of missing are kept apart. A field that is always sent but may have no value is
`X | None`. A field that is left out when there is nothing to say is declared with `left_out()`.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


def left_out(description: str | None = None) -> Any:
    """A field the server leaves out when there is nothing to say. A default factory, because a
    plain default would be written to the OpenAPI document and read there as always present."""
    return Field(default_factory=lambda: None, description=description)


class NoData(BaseModel):
    """A part of the readout with nothing in the period. Nothing else is sent for it."""

    has_data: Literal[False]


class Nothing(BaseModel):
    """An empty object, for a day with nothing recorded."""

    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- glucose


class GlucoseFigures(BaseModel):
    readings: int
    mean_mg_dl: float
    gmi_pct: float
    sd_mg_dl: float
    cv_pct: float | None
    time_70_140_pct: float
    time_70_145_pct: float
    time_above_180_pct: float
    time_below_70_pct: float
    max_mg_dl: float
    min_mg_dl: float
    overnight_median_mg_dl: float = left_out("2 am to 6 am. Left out with no readings in those hours")


class GlucoseStats(GlucoseFigures):
    start: str
    end: str


class NoGlucose(BaseModel):
    """The same summary for a period without readings."""

    start: str
    end: str
    readings: Literal[0]


class GlucosePeriod(GlucoseFigures):
    period_start: str = Field(description="The day, or the Sunday the week starts. Periods without readings are not listed")


class GlucoseHour(BaseModel):
    hour: int = Field(description="0 to 23. Hours without readings are not listed")
    n: int
    mean: float
    p5: float
    p25: float
    median: float
    p75: float
    p95: float


# ---------------------------------------------------------------- meals


class MealFood(BaseModel):
    """One food of a meal, as estimated."""

    food: str
    amount: str = Field(description="The amount assumed, e.g. 1 cup")
    kcal: float
    carbs_g: float
    protein_g: float
    fat_g: float
    fiber_g: float


class MealDay(BaseModel):
    """What the logged meals of one day add up to. Estimates, except carbs the person counted."""

    day: str = Field(description="YYYY-MM-DD")
    meals: int
    without_estimate: int = Field(description="Meals the totals leave out because they have no estimate")
    kcal: float | None
    carbs_g: float | None
    protein_g: float | None
    fat_g: float | None
    fiber_g: float | None


class MealResponse(BaseModel):
    id: int
    logged_here: bool = Field(description="Logged in healthsync, so it can be changed and deleted by id")
    ts: str = Field(description="Local time, YYYY-MM-DDTHH:MM")
    description: str
    food_tags: list[str]
    carbs_g: float | None = Field(description="Carbs the person counted")
    est_kcal: float | None
    est_carbs_g: float | None
    est_protein_g: float | None
    est_fat_g: float | None
    est_fiber_g: float | None
    est_foods: list[MealFood] = Field(description="The estimate food by food. Empty before there is one, and for older meals")
    carbs_used_g: float | None = Field(description="The counted carbs, or the estimate when there are none")
    pre_mg_dl: float | None = Field(description="This and the next three are null with no glucose readings around the meal")
    peak_mg_dl: float | None
    rise_mg_dl: float | None
    minutes_to_peak: int | None


class MealTrend(BaseModel):
    period_start: str
    meals_logged: int
    days_logged: int
    meals_per_logged_day: float
    kcal_per_logged_day: float | None
    kcal_per_meal: float | None
    carbs_g_per_logged_day: float | None
    carbs_g_per_meal: float | None
    protein_g_per_logged_day: float | None
    fat_g_per_logged_day: float | None
    fiber_g_per_logged_day: float | None
    carb_share_of_kcal_pct: int | None
    meals_with_glucose: int
    median_rise_mg_dl: float | None
    pct_meals_peak_over_140: int | None


class MealTrends(BaseModel):
    note: str
    period: Literal["day", "week", "month"]
    rows: list[MealTrend]


# ---------------------------------------------------------------- body


class SleepNight(BaseModel):
    """One night from one source. Oura and the phone record different things, and a field the
    night's source does not have is left out."""

    day: str
    source: Literal["oura", "apple_health", "health_connect"]
    sleep_score: float | None = left_out("Oura only")
    readiness_score: float | None = left_out("Oura only")
    temp_deviation_c: float | None = left_out("Oura only")
    sleep_hours: float | None = left_out()
    avg_hrv_ms: float | None = left_out("RMSSD")
    hrv_sdnn_ms: float | None = left_out("Phone only. Apple's HRV, not comparable with RMSSD")
    lowest_hr_bpm: float | None = left_out()
    avg_hr_bpm: float | None = left_out()


class ActivityDay(BaseModel):
    """One day. The figures of a source that has nothing for the day are left out."""

    day: str
    steps_oura: float | None = left_out()
    active_kcal: float | None = left_out("Oura")
    steps_garmin: float | None = left_out()
    stress_avg: float | None = left_out("Garmin")
    resting_hr_bpm: float | None = left_out("Garmin")
    steps_phone: int = left_out()
    active_kcal_phone: float = left_out()
    resting_hr_bpm_phone: float = left_out()


class Workout(BaseModel):
    day: str
    start: str | None = Field(description="Local time, YYYY-MM-DDTHH:MM")
    activity: str | None
    duration_min: float | None
    distance_m: float | None
    avg_hr_bpm: float | None
    kcal: float | None
    intensity: str | None
    name: str | None = Field(description="The activity's title on Strava")
    elevation_gain_m: float | None = Field(description="Elevation gain from Strava")
    sources: list[Literal["garmin", "strava", "oura", "apple_health", "health_connect"]] = Field(
        description="Every source that recorded this session")


class WeighIn(BaseModel):
    day: str
    weight_lb: float
    bmi: float | None
    body_fat_pct: float | None
    body_water_pct: float | None
    muscle_mass_lb: float | None
    bone_mass_lb: float | None
    lean_mass_lb: float | None = left_out("Phone weigh-ins only")
    source: Literal["garmin", "apple_health", "health_connect"]


class FitnessRow(BaseModel):
    """One day and kind of measure, so a day can have several rows, each with only its own fields."""

    day: str
    source: Literal["garmin", "oura", "apple_health", "health_connect"]
    vo2max: float | None = left_out("Garmin, or the phone for days Garmin has none")
    hrv_last_night_ms: float | None = left_out("Garmin")
    oura_vo2max: float | None = left_out()
    oura_vascular_age: float | None = left_out()


class BodyAndFitness(BaseModel):
    weight: list[WeighIn]
    fitness: list[FitnessRow]


class BloodPressureReading(BaseModel):
    ts: str = Field(description="Local time, YYYY-MM-DDTHH:MM")
    systolic: int
    diastolic: int
    pulse: int | None
    source: str


# ---------------------------------------------------------------- doses and one day


class Dose(BaseModel):
    ts: str = Field(description="Local time, YYYY-MM-DDTHH:MM")
    drug: str
    dose_mg: float | None
    note: str | None
    source: str | None


class DailySummary(BaseModel):
    day: str
    glucose: GlucoseStats | NoGlucose
    meals: list[MealResponse]
    sleep_recovery: SleepNight | Nothing
    activity: ActivityDay | Nothing
    workouts: list[Workout]
    doses: list[Dose]


# ---------------------------------------------------------------- the visit readout


class ReadoutPeriod(BaseModel):
    start: str
    end: str
    days: int
    prior_start: str
    prior_end: str


class ReadoutProfile(BaseModel):
    age: int | None
    sex: str | None
    height_cm: float | None
    medications: list[str]
    timezone: str


class GlucoseChange(BaseModel):
    """This period less the one before. A measure missing from either is left out."""

    mean_mg_dl: float = left_out()
    gmi_pct: float = left_out()
    sd_mg_dl: float = left_out()
    cv_pct: float = left_out()
    time_70_140_pct: float = left_out()
    time_70_145_pct: float = left_out()
    time_above_180_pct: float = left_out()
    time_below_70_pct: float = left_out()
    overnight_median_mg_dl: float = left_out()


class ReadoutGlucoseWeek(BaseModel):
    period_start: str
    readings: int
    mean_mg_dl: float
    gmi_pct: float
    cv_pct: float | None
    time_70_140_pct: float
    time_above_180_pct: float
    time_below_70_pct: float
    overnight_median_mg_dl: float | None


class ReadoutHour(BaseModel):
    hour: int
    mean: float
    median: float


class ReadoutCoverage(BaseModel):
    days_with_readings: int
    days_in_period: int
    pct: int


class ReadoutGlucose(BaseModel):
    has_data: Literal[True]
    current: GlucoseStats
    prior: GlucoseStats | NoGlucose
    change: GlucoseChange
    weekly: list[ReadoutGlucoseWeek]
    highest_hours: list[ReadoutHour]
    lowest_hours: list[ReadoutHour]
    coverage: ReadoutCoverage


class ReadoutMeal(BaseModel):
    date: str
    time: str
    description: str
    carbs_g: float | None
    carbs_logged: bool = Field(description="False when the carbs are an estimate")
    pre_mg_dl: float
    peak_mg_dl: float
    rise_mg_dl: float
    minutes_to_peak: int


class ReadoutMeals(BaseModel):
    has_data: Literal[True]
    meals_logged: int
    days_logged: int
    meals_with_glucose: int
    median_rise_mg_dl: float | None
    pct_peak_over_140: int | None
    largest_rises: list[ReadoutMeal]
    gentlest: list[ReadoutMeal]
    weekly: list[MealTrend]
    note: str


class ReadoutWeighIn(BaseModel):
    day: str
    weight_lb: float
    bmi: float | None
    body_fat_pct: float | None
    muscle_mass_lb: float | None
    body_water_pct: float | None


class WeightChange(BaseModel):
    """The latest weigh-in less the first. A measure missing from either is left out."""

    weight_lb: float
    bmi: float = left_out()
    body_fat_pct: float = left_out()
    muscle_mass_lb: float = left_out()
    body_water_pct: float = left_out()


class WeeklyWeight(BaseModel):
    week_start: str
    weight_lb: float
    n: int


class ReadoutWeight(BaseModel):
    has_data: Literal[True]
    weigh_ins: int
    first: ReadoutWeighIn
    latest: ReadoutWeighIn
    change: WeightChange
    weekly: list[WeeklyWeight]


class BloodPressureCategory(BaseModel):
    category: str
    readings: int


class ReadoutBloodPressure(BaseModel):
    has_data: Literal[True]
    readings: int
    first: str
    last: str
    avg_systolic: float
    avg_diastolic: float
    avg_pulse: float | None
    avg_category: str
    categories: list[BloodPressureCategory]
    above_180_or_120: int
    sources: list[str] = Field(description="Where the readings came from")
    source: str = Field(description="Where the categories come from")
    url: str


class SleepAverages(BaseModel):
    nights: int
    sleep_hours: float | None
    sleep_score: float | None
    readiness_score: float | None
    hrv_ms_oura: float | None
    hrv_ms_phone: float | None = Field(description="RMSSD, from Health Connect")
    hrv_ms_garmin: float | None
    lowest_overnight_hr_bpm: float | None
    resting_hr_bpm_garmin: float | None
    sources: list[str]


class SleepChange(BaseModel):
    """This period less the one before. A measure missing from either is left out."""

    sleep_hours: float = left_out()
    sleep_score: float = left_out()
    readiness_score: float = left_out()
    hrv_ms_oura: float = left_out()
    hrv_ms_phone: float = left_out()
    hrv_ms_garmin: float = left_out()
    lowest_overnight_hr_bpm: float = left_out()
    resting_hr_bpm_garmin: float = left_out()


class ReadoutSleep(BaseModel):
    has_data: Literal[True]
    current: SleepAverages
    prior: SleepAverages
    change: SleepChange


class ActivityBrief(BaseModel):
    avg_steps: float | None
    intensity_minutes_per_week: int | None
    workouts: int


class WorkoutCount(BaseModel):
    activity: str
    count: int


class ActivityAverages(ActivityBrief):
    days_with_steps: int
    days_with_intensity_minutes: int
    workout_minutes: int
    workouts_by_type: list[WorkoutCount]
    vo2max_latest: float | None


class ActivityChange(BaseModel):
    """This period less the one before. A measure missing from either is left out."""

    avg_steps: float = left_out()
    intensity_minutes_per_week: int = left_out()
    workouts: int


class ReadoutActivity(BaseModel):
    has_data: Literal[True]
    current: ActivityAverages
    prior: ActivityBrief
    change: ActivityChange


class DoseChange(BaseModel):
    date: str
    dose_mg: float


class DoseGap(BaseModel):
    from_: str = Field(alias="from")
    to: str
    days: int


class ReadoutDrug(BaseModel):
    drug: str
    doses: int
    first: str
    last: str
    usual_interval_days: float | None = Field(description="Null with fewer than four doses")
    dose_mg_changes: list[DoseChange]
    gaps: list[DoseGap]


class ReadoutMedications(BaseModel):
    """Unlike the sections above, the lists are there even when has_data is false."""

    has_data: bool
    drugs: list[ReadoutDrug]
    listed_without_doses: list[str] = Field(description="Medications in the profile with no dose in the period")


class ReadoutLab(BaseModel):
    analyte: str
    category: str
    latest: str
    latest_date: str
    in_period: bool
    units: str | None
    flag: str
    ref_range: str | None
    zone: str = Field(description="The guideline zone, or empty")
    previous: str | None
    previous_date: str | None
    previous_units: str | None
    direction: Literal["up", "down", "same"] | None
    results: int


class ReadoutLabs(BaseModel):
    """Like the medications, the list is there even when has_data is false."""

    has_data: bool
    in_period: int
    results: list[ReadoutLab]


class ReadoutGap(BaseModel):
    source: str
    issue: str


class Readout(BaseModel):
    period: ReadoutPeriod
    profile: ReadoutProfile
    glucose: ReadoutGlucose | NoData
    meals: ReadoutMeals | NoData
    weight: ReadoutWeight | NoData
    blood_pressure: ReadoutBloodPressure | NoData
    sleep: ReadoutSleep | NoData
    activity: ReadoutActivity | NoData
    medications: ReadoutMedications
    labs: ReadoutLabs
    data_gaps: list[ReadoutGap]
    notes: list[str]


# ---------------------------------------------------------------- recent view


class RecentCell(BaseModel):
    label: str = Field(description="Today, 3 days, 7 days and 30 days (Last night and nights for sleep)")
    value: float | None = Field(description="The measure, or null without enough data")
    display: str = Field(description="The value ready to show, an en dash when there is none")
    note: str


class RecentCard(BaseModel):
    key: Literal["glucose", "sleep", "activity", "meals"]
    title: str
    cells: list[RecentCell] = Field(description="Four cells, from the shortest span to the usual (30 days)")
    headline: int = Field(description="Index of the cell the window puts first")
    verdict: Literal["better", "worse", "usual", "more", "less"] | None
    verdict_text: str = Field(description="The verdict as words, empty when there is none")
    footnote: str
    series: list[list[Any]] = Field(description="Points of [time or day, value] for the sparkline")


class RecentWarning(BaseModel):
    source: str
    text: str


class RecentView(BaseModel):
    window: Literal["today", "3d", "7d"]
    as_of: str = Field(description="Local time the view was made for, YYYY-MM-DDTHH:MM")
    summary: str
    warning: RecentWarning | None = Field(description="Set when a source has failed or gone quiet")
    cards: list[RecentCard] = Field(description="Glucose, sleep, activity and meals, in that order")


# ---------------------------------------------------------------- timeline


class TimelinePoint(BaseModel):
    t: str = Field(description="Local time, YYYY-MM-DDTHH:MM (the start of the hour at hour resolution)")
    v: float
    lo: float | None = Field(description="Lowest in the hour, null at raw resolution")
    hi: float | None = Field(description="Highest in the hour, null at raw resolution")


class TimelineSteps(BaseModel):
    start: str
    end: str
    steps: int = Field(description="Steps in the hour (raw) or the day (hour resolution)")


class TimelineMeal(BaseModel):
    id: int
    t: str
    description: str | None
    kcal: float | None
    pre_mg_dl: float | None
    peak_mg_dl: float | None
    rise_mg_dl: float | None


class TimelineWorkout(BaseModel):
    start: str
    end: str | None
    activity: str | None
    source: str


class TimelineNight(BaseModel):
    day: str = Field(description="The day the night ends, YYYY-MM-DD")
    start: str | None = Field(description="Bedtime, local time")
    end: str | None = Field(description="Wake time, local time")
    hours: float | None
    deep_hours: float | None = Field(description="Hours of deep sleep, null when the source recorded no stages")
    rem_hours: float | None = Field(description="Hours of REM sleep, null when the source recorded no stages")
    source: str


class Timeline(BaseModel):
    start: str
    end: str
    resolution: Literal["raw", "hour"] = Field(description="raw for spans up to 3 days, hour beyond")
    glucose: list[TimelinePoint]
    heart_rate: list[TimelinePoint] = Field(description="From the phone only")
    steps: list[TimelineSteps]
    meals: list[TimelineMeal]
    workouts: list[TimelineWorkout]
    sleep: list[TimelineNight]
