"""The printable visit readout at /readout: the last 30, 90 or 180 days in tables, for a clinician.

`register` is called by create_app with the app's own render and login_required helpers. The
numbers come from `queries.visit_readout`, the same summary the visit_readout MCP tool returns.
"""

from __future__ import annotations

from datetime import date, timedelta

from flask import request

from healthsync import queries
from healthsync.db.models import session_scope

DAY_CHOICES = (30, 90, 180)

READOUT = """
<style>
.readout h2{border-bottom:2px solid #ddd;padding-bottom:4px}
.readout table{margin:8px 0 14px}.readout td.n,.readout th.n{text-align:right}
.readout .lede{font-size:15px}.days a{margin-right:10px}.days a.on{font-weight:700;text-decoration:none}
@media print{
  nav,footer,.no-print{display:none!important}
  body{max-width:none;margin:0;color:#000;background:#fff;font-size:12px}
  .readout td,.readout th{font-size:11px;padding:3px 5px;border-color:#bbb!important}
  .readout table,.readout .keep{break-inside:avoid;page-break-inside:avoid}
  .readout h2{break-after:avoid;page-break-after:avoid;margin-top:16px}
  a{color:#000;text-decoration:none}
}
</style>
{% macro num(v, unit='', signed=false) %}{% if v is none %}<span class=muted>none</span>{% else %}{{ ('%+g' if signed else '%g')|format(v) }}{{ unit }}{% endif %}{% endmacro %}
{% macro hour(h) %}{{ '%d:00'|format(h) }}{% endmacro %}
<div class=readout>
<h1>Health data readout{% if name %} for {{ name }}{% endif %}</h1>
<p class=lede>{{ r.period.start|day }} to {{ r.period.end|day }}, {{ r.period.days }} days.
Compared with the {{ r.period.days }} days before, {{ r.period.prior_start|day }} to {{ r.period.prior_end|day }}.</p>
<p class="days no-print">Period {% for d in choices %}<a href="{{ url_for('readout', days=d) }}"{% if d == days %} class=on aria-current=page{% endif %}>{{ d }} days</a>{% endfor %}
<button type=button onclick="window.print()">Print</button></p>
<p class=no-print>Going to an appointment? <a href="{{ url_for('visit_reports') }}">Make a visit report</a>, a PDF with charts, your questions and the labs you want to ask for.</p>

<div class=keep><h2>About</h2><table>
<tr><th>Age</th><td>{{ r.profile.age if r.profile.age is not none else 'not set' }}</td>
<th>Sex</th><td>{{ r.profile.sex or 'not set' }}</td>
<th>Height</th><td>{% if r.profile.height_cm %}{{ '%g'|format(r.profile.height_cm) }} cm{% else %}not set{% endif %}</td></tr>
<tr><th>Medications</th><td colspan=5>{{ r.profile.medications|join(', ') or 'none listed' }}</td></tr>
</table></div>

<h2>Glucose</h2>
{% set g = r.glucose %}
{% if g.has_data %}
<div class=keep><table><tr><th>Measure</th><th class=n>This period</th><th class=n>Period before</th><th class=n>Change</th></tr>
{% for key, label, unit in glucose_rows %}<tr><td>{{ label }}</td><td class=n>{{ num(g.current.get(key), unit) }}</td>
<td class=n>{{ num(g.prior.get(key), unit) }}</td><td class=n>{{ num(g.change.get(key), unit, true) }}</td></tr>{% endfor %}
</table>
<p class=muted>Readings on {{ g.coverage.days_with_readings }} of {{ g.coverage.days_in_period }} days ({{ g.coverage.pct }}%).
Highest hours of the day {% for h in g.highest_hours %}{{ hour(h.hour) }} (mean {{ num(h.mean) }}){{ ', ' if not loop.last }}{% endfor %}.
Lowest {% for h in g.lowest_hours %}{{ hour(h.hour) }} (mean {{ num(h.mean) }}){{ ', ' if not loop.last }}{% endfor %}.</p></div>
<h3>By week</h3>
<table><tr><th>Week of</th><th class=n>Mean</th><th class=n>GMI</th><th class=n>CV</th><th class=n>70 to 140</th><th class=n>Above 180</th><th class=n>Below 70</th></tr>
{% for w in g.weekly %}<tr><td>{{ w.period_start|day }}</td><td class=n>{{ num(w.mean_mg_dl) }}</td><td class=n>{{ num(w.gmi_pct, '%') }}</td>
<td class=n>{{ num(w.cv_pct, '%') }}</td><td class=n>{{ num(w.time_70_140_pct, '%') }}</td><td class=n>{{ num(w.time_above_180_pct, '%') }}</td>
<td class=n>{{ num(w.time_below_70_pct, '%') }}</td></tr>{% endfor %}</table>
{% else %}<p class=muted>No glucose readings in this period.</p>{% endif %}

<h2>Meals</h2>
{% set m = r.meals %}
{% if m.has_data %}
<p>{{ m.meals_logged }} meals logged on {{ m.days_logged }} days. {{ m.meals_with_glucose }} have glucose readings around them{% if m.median_rise_mg_dl is not none %},
with a median rise of {{ num(m.median_rise_mg_dl) }} mg/dL and {{ m.pct_peak_over_140 }}% peaking above 140{% endif %}.</p>
{% for title, rows in [('Largest glucose rises', m.largest_rises), ('Gentlest meals', m.gentlest)] if rows %}
<div class=keep><h3>{{ title }}</h3><table><tr><th>Date</th><th>Meal</th><th class=n>Carbs</th><th class=n>Before</th><th class=n>Peak</th><th class=n>Rise</th></tr>
{% for x in rows %}<tr><td>{{ x.date|day }} {{ x.time }}</td><td>{{ x.description }}</td>
<td class=n>{% if x.carbs_g is not none %}{{ '%g'|format(x.carbs_g) }} g{% if not x.carbs_logged %} est.{% endif %}{% else %}<span class=muted>none</span>{% endif %}</td>
<td class=n>{{ num(x.pre_mg_dl) }}</td><td class=n>{{ num(x.peak_mg_dl) }}</td><td class=n>{{ num(x.rise_mg_dl, '', true) }}</td></tr>{% endfor %}
</table></div>{% endfor %}
<h3>By week</h3>
<table><tr><th>Week of</th><th class=n>Meals</th><th class=n>Days logged</th><th class=n>Calories per logged day</th><th class=n>Carbs per logged day</th><th class=n>Median rise</th><th class=n>Peaks above 140</th></tr>
{% for w in m.weekly %}<tr><td>{{ w.period_start|day }}</td><td class=n>{{ w.meals_logged }}</td><td class=n>{{ w.days_logged }}</td>
<td class=n>{{ num(w.kcal_per_logged_day) }}</td><td class=n>{{ num(w.carbs_g_per_logged_day, ' g') }}</td><td class=n>{{ num(w.median_rise_mg_dl) }}</td>
<td class=n>{{ num(w.pct_meals_peak_over_140, '%') }}</td></tr>{% endfor %}</table>
<p class=muted>{{ m.note }}</p>
{% else %}<p class=muted>No meals logged in this period.</p>{% endif %}

<h2>Weight and body composition</h2>
{% set w = r.weight %}
{% if w.has_data %}
<div class=keep><table><tr><th>Measure</th><th class=n>First, {{ w.first.day|day }}</th><th class=n>Latest, {{ w.latest.day|day }}</th><th class=n>Change</th></tr>
{% for key, label, unit in weight_rows %}{% if w.first.get(key) is not none or w.latest.get(key) is not none %}
<tr><td>{{ label }}</td><td class=n>{{ num(w.first.get(key), unit) }}</td><td class=n>{{ num(w.latest.get(key), unit) }}</td><td class=n>{{ num(w.change.get(key), unit, true) }}</td></tr>{% endif %}{% endfor %}
</table>
<p class=muted>{{ w.weigh_ins }} weigh-ins. Weekly average weight {% for x in w.weekly %}{{ num(x.weight_lb) }}{{ ', ' if not loop.last }}{% endfor %} lb.</p></div>
{% else %}<p class=muted>No weigh-ins in this period.</p>{% endif %}

<h2>Blood pressure</h2>
{% set bp = r.blood_pressure %}
{% if bp.has_data %}
<div class=keep><p>{{ bp.readings }} readings, {{ bp.first|day }} to {{ bp.last|day }}. Average {{ num(bp.avg_systolic) }}/{{ num(bp.avg_diastolic) }} mmHg
({{ bp.avg_category|lower }}){% if bp.avg_pulse is not none %}, pulse {{ num(bp.avg_pulse) }}{% endif %}.</p>
<table><tr><th>Category</th><th class=n>Readings</th></tr>
{% for c in bp.categories %}<tr><td>{{ c.category }}</td><td class=n>{{ c.readings }}</td></tr>{% endfor %}
{% if bp.above_180_or_120 %}<tr><td>Above 180 systolic or 120 diastolic</td><td class=n>{{ bp.above_180_or_120 }}</td></tr>{% endif %}
</table><p class=muted>Categories from the {{ bp.source }}. The higher of the systolic and diastolic category applies.</p></div>
{% else %}<p class=muted>No blood pressure readings in this period.</p>{% endif %}

<h2>Sleep and recovery</h2>
{% set sl = r.sleep %}
{% if sl.has_data %}
<div class=keep><table><tr><th>Average</th><th class=n>This period</th><th class=n>Period before</th><th class=n>Change</th></tr>
{% for key, label, unit in sleep_rows %}{% if sl.current.get(key) is not none %}<tr><td>{{ label }}</td><td class=n>{{ num(sl.current.get(key), unit) }}</td>
<td class=n>{{ num(sl.prior.get(key), unit) }}</td><td class=n>{{ num(sl.change.get(key), unit, true) }}</td></tr>{% endif %}{% endfor %}
</table><p class=muted>{{ sl.current.nights }} nights with sleep recorded{% if sl.current.sources %}, from {{ sl.current.sources|map('replace', 'apple_health', 'Apple Health')|map('replace', 'health_connect', 'Health Connect')|map('replace', 'oura', 'Oura')|join(' and ') }}{% endif %}.</p></div>
{% else %}<p class=muted>No sleep data in this period.</p>{% endif %}

<h2>Activity</h2>
{% set a = r.activity %}
{% if a.has_data %}
<div class=keep><table><tr><th>Measure</th><th class=n>This period</th><th class=n>Period before</th><th class=n>Change</th></tr>
<tr><td>Steps per day</td><td class=n>{{ num(a.current.avg_steps) }}</td><td class=n>{{ num(a.prior.avg_steps) }}</td><td class=n>{{ num(a.change.get('avg_steps'), '', true) }}</td></tr>
<tr><td>Intensity minutes per week</td><td class=n>{{ num(a.current.intensity_minutes_per_week) }}</td><td class=n>{{ num(a.prior.intensity_minutes_per_week) }}</td>
<td class=n>{{ num(a.change.get('intensity_minutes_per_week'), '', true) }}</td></tr>
<tr><td>Workouts</td><td class=n>{{ a.current.workouts }}</td><td class=n>{{ a.prior.workouts }}</td><td class=n>{{ num(a.change.get('workouts'), '', true) }}</td></tr>
</table>
<p class=muted>{% if a.current.workouts %}{{ a.current.workout_minutes }} workout minutes, {% for x in a.current.workouts_by_type %}{{ x.activity }} {{ x.count }}{{ ', ' if not loop.last }}{% endfor %}.{% endif %}
{% if a.current.vo2max_latest is not none %} Latest VO2 max {{ num(a.current.vo2max_latest) }}.{% endif %}
Intensity minutes count vigorous minutes twice.</p></div>
{% else %}<p class=muted>No activity data in this period.</p>{% endif %}

<h2>Medications</h2>
{% set md = r.medications %}
{% if md.has_data %}
<table><tr><th>Drug</th><th class=n>Doses</th><th>First</th><th>Last</th><th class=n>Usual interval</th><th>Dose changes</th><th>Gaps</th></tr>
{% for d in md.drugs %}<tr><td>{{ d.drug }}</td><td class=n>{{ d.doses }}</td><td>{{ d.first|day }}</td><td>{{ d.last|day }}</td>
<td class=n>{% if d.usual_interval_days is not none %}{{ '%g'|format(d.usual_interval_days) }} days{% else %}<span class=muted>too few doses</span>{% endif %}</td>
<td>{% for c in d.dose_mg_changes %}{{ '%g'|format(c.dose_mg) }} mg from {{ c.date|day }}{{ '; ' if not loop.last }}{% else %}<span class=muted>none logged</span>{% endfor %}</td>
<td>{% for x in d.gaps %}{{ x.days }} days, {{ x.from|day }} to {{ x.to|day }}{{ '; ' if not loop.last }}{% else %}none{% endfor %}</td></tr>{% endfor %}
</table>
{% else %}<p class=muted>No doses logged in this period.</p>{% endif %}
{% if md.listed_without_doses %}<p class=muted>Listed in the profile with no doses logged in this period, {{ md.listed_without_doses|join(', ') }}.</p>{% endif %}

<h2>Labs</h2>
{% set lb = r.labs %}
{% if lb.has_data %}
<table><tr><th>Test</th><th class=n>Latest</th><th>Date</th><th class=n>Previous</th><th>Date</th><th>Direction</th><th>Guideline zone</th><th>Lab range</th><th>Flag</th></tr>
{% for x in lb.results %}<tr><td>{{ x.analyte }}</td><td class=n>{{ x.latest }} {{ x.units }}</td><td>{{ x.latest_date|day }}</td>
<td class=n>{% if x.previous is not none %}{{ x.previous }} {{ x.previous_units }}{% else %}<span class=muted>none</span>{% endif %}</td>
<td>{% if x.previous_date %}{{ x.previous_date|day }}{% endif %}</td><td>{{ x.direction or '' }}</td><td>{{ x.zone }}</td><td>{{ x.ref_range }}</td><td>{{ x.flag }}</td></tr>{% endfor %}
</table>
<p class=muted>The latest result of each test, including results from before this period. {{ lb.in_period }} of {{ lb.results|length }} tests have a result from this period.</p>
{% else %}<p class=muted>No lab results stored.</p>{% endif %}

<div class=keep><h2>What is missing</h2>
{% if r.data_gaps %}<table><tr><th>Source</th><th>Issue</th></tr>
{% for x in r.data_gaps %}<tr><td>{{ x.source }}</td><td>{{ x.issue }}</td></tr>{% endfor %}</table>
{% else %}<p>Every source is up to date.</p>{% endif %}</div>

<div class=keep><h2>Notes</h2><ul>{% for n in r.notes %}<li>{{ n }}</li>{% endfor %}</ul></div>
</div>
"""

GLUCOSE_ROWS = [
    ("mean_mg_dl", "Mean glucose", " mg/dL"),
    ("gmi_pct", "GMI", "%"),
    ("time_70_140_pct", "Time 70 to 140", "%"),
    ("time_above_180_pct", "Time above 180", "%"),
    ("time_below_70_pct", "Time below 70", "%"),
    ("cv_pct", "Variability (CV)", "%"),
    ("sd_mg_dl", "Standard deviation", " mg/dL"),
    ("overnight_median_mg_dl", "Overnight median, 2 to 6 am", " mg/dL"),
    ("readings", "Readings", ""),
]
WEIGHT_ROWS = [
    ("weight_lb", "Weight", " lb"),
    ("bmi", "BMI", ""),
    ("body_fat_pct", "Body fat", "%"),
    ("muscle_mass_lb", "Muscle mass", " lb"),
    ("body_water_pct", "Body water", "%"),
]
SLEEP_ROWS = [
    ("sleep_hours", "Sleep hours", ""),
    ("sleep_score", "Sleep score", ""),
    ("readiness_score", "Readiness score", ""),
    ("hrv_ms_oura", "HRV, Oura", " ms"),
    ("hrv_ms_phone", "HRV, phone (RMSSD)", " ms"),
    ("hrv_ms_garmin", "HRV, Garmin", " ms"),
    ("lowest_overnight_hr_bpm", "Lowest overnight heart rate", " bpm"),
    ("resting_hr_bpm_garmin", "Resting heart rate, Garmin", " bpm"),
]


def register(app, render, login_required) -> None:
    @app.get("/readout")
    @login_required
    def readout():
        from healthsync.tenancy import current_profile

        days = request.args.get("days", type=int)
        days = days if days in DAY_CHOICES else 90
        end = date.today()
        with session_scope() as s:
            r = queries.visit_readout(s, end - timedelta(days=days - 1), end)
        return render(
            READOUT, r=r, days=days, choices=DAY_CHOICES, name=current_profile().owner_name,
            glucose_rows=GLUCOSE_ROWS, weight_rows=WEIGHT_ROWS, sleep_rows=SLEEP_ROWS,
        )
