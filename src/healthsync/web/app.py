"""Small Flask web UI: sign in, upload Clarity exports and lab CSVs, log doses, connect Oura,
store the Garmin key, and see sync status. Everything except /healthz needs a signed-in account;
each request runs as that user, so every query sees only their data (healthsync.tenancy).

Run locally with `healthsync web`. On AWS, gunicorn serves it behind Caddy.
"""

from __future__ import annotations

import functools
import re
import secrets
import time
from datetime import date, datetime, timedelta

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template_string,
    request,
    send_from_directory,
    session,
    url_for,
)
from markupsafe import Markup

from healthsync import accounts, legal, meals, queries, saved_meals, schedules, tenancy, uploads
from healthsync import connections as conn
from healthsync.config import get_settings
from healthsync.db.models import session_scope
from healthsync.security import client_ip, throttle
from healthsync.uploads import KINDS, MAX_UPLOAD_MB

PAGE = """<!doctype html><html><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>healthsync</title>
<link rel=icon href="/favicon.ico" sizes="any"><link rel=icon href="{{ url_for('static', filename='favicon.svg') }}" type="image/svg+xml">
<link rel=apple-touch-icon href="/apple-touch-icon.png"><meta name=theme-color content="#009640">
<meta name=apple-mobile-web-app-title content="healthsync">
<style>
:root{color-scheme:light dark}
body{font:16px system-ui;max-width:720px;margin:24px auto;padding:0 16px;color:#222;background:#fff}
@media (prefers-color-scheme:dark){body{color:#efefef;background:#191919}a{color:#7fb4f5}td,th{border-color:#333!important}
.flash{background:#1f3324!important}.err{background:#3a2020!important}input,select,button{background:#2a2a2a;color:#efefef;border:1px solid #444}}
h1{font-size:22px}h2{font-size:18px;margin-top:28px}nav a{margin-right:14px}
input,select,button{font:inherit;padding:8px;margin:4px 0}table{border-collapse:collapse;width:100%}
td,th{border-bottom:1px solid #ddd;padding:6px;text-align:left;font-size:14px}.flash{background:#eef6ee;padding:8px}
.err{background:#fbeaea}
.cards{display:grid;gap:14px;margin-top:16px}
.card{border:1px solid #ddd;border-radius:10px;padding:14px 16px}
.card-head{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}
.saved-meal{display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px;padding:8px 0;border-bottom:1px solid #ddd}.saved-meal form{margin:0}.saved-meals h3{font-size:15px;margin:12px 0 4px}
.card h2{margin:0;font-size:17px}.card p{margin:8px 0}.muted{color:#666;font-size:14px}
.light{display:inline-flex;align-items:center;gap:7px;font-size:14px;font-weight:600;white-space:nowrap}
.light::before{content:"";width:11px;height:11px;border-radius:50%;background:#9a9a9a;box-shadow:0 0 0 3px #9a9a9a33}
.light.ok::before{background:#0aac23;box-shadow:0 0 0 3px #0aac2333}
.light.stale::before{background:#fbb315;box-shadow:0 0 0 3px #fbb31533}
.light.error::before{background:#dc3c3d;box-shadow:0 0 0 3px #dc3c3d33}
.problem{background:#fbeaea;border-radius:6px;padding:8px 10px;font-size:14px}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}.row input{flex:1;min-width:180px}
details{font-size:14px;margin-top:6px}summary{cursor:pointer;color:#666}
button.link{background:none;border:none;color:#2463b4;padding:0;cursor:pointer;text-decoration:underline}
.summary .big{font-size:18px;margin:0 0 6px}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:12px;margin:16px 0}
.tile{display:flex;flex-direction:column;gap:4px;border:1px solid #ddd;border-radius:10px;padding:12px 14px;color:inherit;text-decoration:none}
.tile:hover{border-color:#257de0}.tile-label{font-size:14px;color:#666}.tile-value{font-size:24px;font-weight:600}
.tile-asof{font-size:12px;color:#888}.trend{font-size:13px}.trend.better{color:#08801b}.trend.worse{color:#b62f30}.trend.steady{color:#666}
.spark polyline{fill:none;stroke:#257de0;stroke-width:2;stroke-linejoin:round}.spark circle{fill:#257de0}
.dose-card .countdown{font-size:18px;font-weight:600;margin:6px 0 2px}
.meter{height:10px;border-radius:5px;background:#ebebeb;overflow:hidden;margin:8px 0 4px}
.meter span{display:block;height:100%;background:#257de0}.meter.due span{background:#fbb315}.meter.overdue span{background:#dc3c3d}
.editor label{display:inline-block;margin:4px 12px 4px 0}.editor fieldset{border:1px solid #ddd;border-radius:8px;margin:8px 0}
.next-dose{margin:12px 0}
ul.plain{list-style:none;padding:0;margin:8px 0}ul.plain li{margin:6px 0}.card-head a{font-size:14px}
@media (prefers-color-scheme:dark){.tile{border-color:#383838}.tile-label,.trend.steady{color:#a8a8a8}.tile-asof{color:#8a8a8a}
.trend.better{color:#3cc552}.trend.worse{color:#f06a6b}.spark polyline{stroke:#338ced}.spark circle{fill:#338ced}}
@media (prefers-color-scheme:dark){.meter{background:#2c2c2c}.meter span{background:#338ced}.editor fieldset{border-color:#383838}}
@media (prefers-color-scheme:dark){.saved-meal{border-color:#3a3a3a}}
@media (prefers-color-scheme:dark){.card{border-color:#383838}.muted,summary{color:#a8a8a8}.problem{background:#3a2020}button.link{background:none;border:none;color:#7fb4f5}}
</style></head><body>
{% if signed_in %}<nav><a href="{{ url_for('home') }}">Home</a><a href="{{ url_for('upload') }}">Upload</a>
<a href="{{ url_for('charts_page', tab='glucose') }}">Charts</a><a href="{{ url_for('readout') }}">Readout</a>
<a href="{{ url_for('dose') }}">Doses</a><a href="{{ url_for('connections') }}">Connections</a>
<a href="{{ url_for('profile') }}">Profile</a>{% if is_admin %}<a href="{{ url_for('admin') }}">Admin</a>{% endif %}
<form method=post action="{{ url_for('logout') }}" style="display:inline"><input type=hidden name=csrf value="{{ csrf }}"><button>Sign out</button></form></nav>{% endif %}
{% for cat, msg in get_flashed_messages(with_categories=true) %}<p class="flash {{ cat }}">{{ msg }}</p>{% endfor %}
{{ body|safe }}
<footer class=muted style="margin:40px 0 16px;font-size:13px">{{ copyright }}
No guarantee of data security or HIPAA compliance; use at your own risk.
<a href="/disclaimer">Disclaimer</a> · <a href="/terms">Terms</a> · <a href="/privacy">Privacy</a></footer></body></html>"""

COPYRIGHT = legal.COPYRIGHT


# Upload and import log, shared by the home and upload pages.
UPLOAD_TABLE = """{% if uploads %}<table><tr><th>When</th><th>Type</th><th>File</th><th>Result</th><th>Status</th></tr>
    {% for u in uploads %}<tr><td>{{ u.uploaded_at|local(false) }}</td><td>{{ kinds.get(u.kind, u.kind) }}</td>
    <td>{{ u.filename or ('via the Claude connector' if u.kind.endswith('_mcp') else ('from the app' if u.kind.endswith('_app') else '')) }}</td>
    <td>{{ u.summary if u.status == 'ok' else u.error }}</td>
    <td{% if u.status != 'ok' %} class=err{% endif %}>{{ u.status }}</td></tr>{% endfor %}</table>
    {% else %}<p>No uploads yet.</p>{% endif %}"""


CONNECTIONS = """{% macro head(title, h, anchor) %}<div class=card-head id="{{ anchor }}"><h2>{{ title }}</h2>
<span class="light {{ h.level }}">{{ h.label }}</span></div>{% endmacro %}
{% macro synced(src) %}{% if status[src] and status[src].last_success %}<p class=muted>Last synced {{ status[src].last_success|local }}{% if status[src].data_through %}, data through {{ status[src].data_through|day }}{% endif %}.</p>{% endif %}
{% if status[src] and status[src].last_error %}<p class=problem><strong>Last sync failed.</strong> {{ status[src].fix|replace(' on the Connections page', '') }}
<br><small>{{ status[src].last_error[:200] }}</small></p>{% endif %}{% endmacro %}
<h1>Connections</h1>
<p><span class="light {{ summary }}">{{ {'ok': 'Everything is connected and syncing', 'stale': 'Something needs a look', 'error': 'A connection needs fixing'}[summary] }}</span></p>
<p class=muted>Oura and Garmin sync automatically twice a day. Next sync {{ next_sync|local }}.</p>
<div class=cards>

<section class=card>{{ head('Oura ring', health.oura, 'oura') }}
<p>Sleep, readiness, HRV, overnight heart rate, blood oxygen and workouts.</p>{{ synced('oura') }}
<form method=get action="{{ url_for('oura_start') }}"><button>{{ 'Reconnect Oura' if connected.oura else 'Connect Oura' }}</button></form>
{% if connected.oura and health.oura.level == 'ok' %}<p class=muted>No action needed. Reconnect only if Oura asks you to or a sync fails.</p>{% endif %}
</section>

{% if strava_available or connected.strava %}<section class=card>{{ head('Strava', health.strava, 'strava') }}
<p>Workouts you log in Strava, for when your watch or phone does not send them. Sessions the other sources already have are counted once.</p>{{ synced('strava') }}
{% if strava_available %}<form method=get action="{{ url_for('strava_start') }}"><button class=plain aria-label="{{ 'Reconnect Strava' if connected.strava else 'Connect with Strava' }}" style="background:none;border:none;padding:0"><img src="{{ url_for('static', filename='strava/connect.svg') }}" alt="{{ 'Reconnect Strava' if connected.strava else 'Connect with Strava' }}" width=190 height=38></button></form>{% endif %}
{% if connected.strava %}<form method=post action="{{ url_for('strava_disconnect') }}"><input type=hidden name=csrf value="{{ csrf }}">
<button class=link>Disconnect Strava and remove its workouts</button></form>{% endif %}
<p><img src="{{ url_for('static', filename='strava/powered-by.svg') }}" alt="Powered by Strava" width=150 height=15></p>
</section>

{% endif %}<section class=card>{{ head('Garmin', health.garmin, 'garmin') }}
<p>Steps, intensity minutes, VO2 max, the Index scale, sleep and workouts.</p>{{ synced('garmin') }}
{% if key_saved %}<p class=muted>Key saved {{ key_saved|day }}. Garmin keys last up to a year.</p>{% endif %}
<form method=post action="{{ url_for('garmin_key') }}"><input type=hidden name=csrf value="{{ csrf }}">
<div class=row><input type=password name=garmin_key placeholder="{{ 'Paste a new key to replace it' if connected.garmin else 'Paste your Garmin personal API key' }}" autocomplete=off required>
<button>{{ 'Replace key' if connected.garmin else 'Save key' }}</button></div></form>
<details><summary>Where do I get a key?</summary><p>In Garmin Connect on the web, open Settings, then Personal API Key, and create one.</p></details>
</section>

<section class=card>{{ head('Garmin blood pressure', health.garmin_bp, 'garmin-bp') }}
<p>Index BPM cuff readings, which Garmin's official API does not share.</p>{{ synced('garmin_bp') }}
{% if needs_code %}
<form method=post action="{{ url_for('garmin_bp_login') }}"><input type=hidden name=csrf value="{{ csrf }}">
<p>Enter the code Garmin just sent you.</p>
<div class=row><input name=code inputmode=numeric autocomplete=one-time-code placeholder="One-time code" required autofocus>
<button>Finish signing in</button></div></form>
<form method=post action="{{ url_for('garmin_bp_login') }}"><input type=hidden name=csrf value="{{ csrf }}">
<button class=link name=action value=cancel>Start over</button></form>
{% elif not connected.garmin_bp or health.garmin_bp.level == 'error' %}
<form method=post action="{{ url_for('garmin_bp_login') }}"><input type=hidden name=csrf value="{{ csrf }}">
<p>Sign in with your Garmin Connect account.</p>
<div class=row><input type=email name=email placeholder="Garmin email" autocomplete=off required>
<input type=password name=password placeholder="Garmin password" autocomplete=off required>
<button>Sign in</button></div>
<p class=muted>Your password goes to Garmin to sign in and is never saved. healthsync keeps only the session Garmin returns.</p></form>
{% else %}
<form method=post action="{{ url_for('garmin_bp_login') }}"><input type=hidden name=csrf value="{{ csrf }}">
<p class=muted>Signed in to Garmin Connect. <button class=link name=action value=disconnect>Sign out</button></p></form>
{% endif %}
<details><summary>About this connection</summary><p>Garmin's official API has no blood pressure endpoint, so this uses
the unofficial python-garminconnect library, which signs in the way the Garmin Connect app does. If Garmin changes its
sign-in, this card turns red and the home page says so.</p></details>
</section>

<section class=card>{{ head('FreeStyle Libre', health.libre, 'libre') }}
<p>Glucose from a FreeStyle Libre 2 or 3, every 5 minutes, through LibreLinkUp.</p>{{ synced('libre') }}
{% if not connected.libre or health.libre.level == 'error' %}
<form method=post action="{{ url_for('libre_login') }}"><input type=hidden name=csrf value="{{ csrf }}">
<details{% if not connected.libre %} open{% endif %}><summary>How to set it up</summary>
<ol>{% for step in libre_guide.steps %}<li>{{ step }}</li>{% endfor %}</ol>
<ul class=muted>{% for note in libre_guide.notes %}<li>{{ note }}</li>{% endfor %}</ul></details>
<div class=row><input type=email name=email placeholder="LibreLinkUp email" autocomplete=off required>
<input type=password name=password placeholder="LibreLinkUp password" autocomplete=off required>
<button name=action value=connect>Connect</button></div></form>
{% else %}
<form method=post action="{{ url_for('libre_login') }}"><input type=hidden name=csrf value="{{ csrf }}">
<p class=muted>Connected through LibreLinkUp. <button class=link name=action value=disconnect>Disconnect</button></p></form>
{% endif %}
<details><summary>About this connection</summary><p>Abbott's Libre app does not share glucose with your phone's health app, so
healthsync reads it the way Abbott's LibreLinkUp app does, through an API Abbott has not published. LibreLinkUp keeps
only the last 12 hours, so readings start when you connect. If Abbott changes it, this card turns red and the home page
says so.</p></details>
</section>

{% for src in ('apple_health', 'health_connect') if connected.get(src) %}
<section class=card>{{ head(status[src].label, health[src], src|replace('_', '-')) }}
<p>{{ status[src].brings }}.</p>{{ synced(src) }}
<p class=muted>The app sends new data in the background. To stop, turn off its access in {{ 'the Health app' if src == 'apple_health' else 'Health Connect' }} on your phone.</p>
</section>{% endfor %}

<section class=card>{{ head('AI assistants', {'level': 'ok' if claude.connected else 'off', 'label': ('Connected, ' ~ claude.assistants|join(', ')) if claude.assistants else ('Connected' if claude.connected else 'Not connected')}, 'claude') }}
<p>Use healthsync from Claude, ChatGPT, Gemini, Grok, Meta Muse or another AI assistant that supports MCP connectors. Each one can read your data, log meals and doses, and add lab results and blood pressure readings. You can connect more than one.</p>
<div class=row><input id=mcp-url value="{{ mcp_url }}" readonly aria-label="Connector address">
<button type=button onclick="navigator.clipboard.writeText(document.getElementById('mcp-url').value);this.textContent='Copied'">Copy</button></div>
{% for g in assistant_guides %}<details{% if not claude.connected and loop.first %} open{% endif %}><summary>{{ g.name }}</summary>
<ol>{% for step in g.steps %}<li>{{ step }}</li>{% endfor %}</ol>{% if g.note %}<p class=muted>{{ g.note }}</p>{% endif %}</details>
{% endfor %}
<p class=muted>After healthsync gains new tools, remove and re-add the connector so your assistant sees them.</p>
</section>
</div>"""


def sparkline(points, width: int = 132, height: int = 34) -> Markup:
    """A tiny inline SVG line for a home tile: the daily values, the last one marked."""
    vals = [v for _, v in points or [] if v is not None]
    if len(vals) < 2:
        return Markup("")
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1
    step = (width - 6) / (len(vals) - 1)
    xy = [(3 + i * step, height - 4 - (v - lo) / span * (height - 8)) for i, v in enumerate(vals)]
    path = " ".join(f"{x:.1f},{y:.1f}" for x, y in xy)
    x, y = xy[-1]
    return Markup(f'<svg class=spark viewBox="0 0 {width} {height}" width="{width}" height="{height}" aria-hidden=true>'
                  f'<polyline points="{path}"/><circle cx="{x:.1f}" cy="{y:.1f}" r="3"/></svg>')


HOME = """<h1>Home</h1>
{% if next_dose %}<p class=next-dose><span class="light {{ dose_light[next_dose.state] }}">Next dose</span>
<a href="{{ url_for('dose') }}">{{ next_dose.drug }}, {{ next_dose.next_due_text }}{% if next_dose.state != 'ok' %}, {{ dose_word[next_dose.state]|lower }}{% endif %}</a></p>{% endif %}
<section class="card summary"><p class=big>{{ h.summary.text }}</p>
<p class=muted>Each measure compares your latest {{ h.window.recent_days }} days with the {{ h.window.baseline_days // 7 }} weeks before
(blood pressure uses 30 days against the 90 before). Select a measure to see its chart.</p></section>

<div class=tiles>{% for m in h.metrics %}
<a class=tile href="{{ links[m.link] ~ '#' ~ m.chart if m.link in links else '#' }}">
<span class=tile-label>{{ m.label }}</span>
<span class=tile-value>{{ m.display }}</span>
{% if m.zone %}<span class="light {{ {'good': 'ok', 'warning': 'stale', 'serious': 'error', 'critical': 'error'}.get(m.zone.level, '') }}">{{ m.zone.label }}</span>{% endif %}
{% if m.direction %}<span class="trend {{ m.direction }}">{{ '■' if m.direction == 'steady' else ('▲' if (m.change or 0) > 0 else '▼') }}
{{ {'better': 'Better', 'worse': 'Worse', 'steady': 'Steady'}[m.direction] }}, {{ m.change_text }}</span>
{% elif m.change_text %}<span class=trend>{{ m.change_text }}</span>{% elif m.value is not none %}<span class=trend>Not enough earlier data to compare</span>{% endif %}
{{ m.spark|sparkline }}
{% if m.as_of %}<span class=tile-asof>through {{ m.as_of|shortday }}</span>{% endif %}
</a>{% endfor %}</div>

<div class=cards>
<section class=card><div class=card-head><h2>Connections</h2><a href="{{ url_for('connections') }}">Manage</a></div>
{% if status %}<ul class=plain>{% for r in status %}<li><span class="light {{ r.health.level }}">{{ r.label }}</span>
<span class=muted>{{ r.health.label }}, last synced {{ r.last_success|local }}</span>
{% if r.last_error %}<br><small>{{ r.fix }}</small>{% endif %}</li>{% endfor %}</ul>
<p class=muted>Oura and Garmin sync at {{ schedule }}. Next sync {{ next_sync|local }}.</p>
{% else %}<p>Nothing is connected yet. <a href="{{ url_for('connections') }}">Connect Oura and Garmin</a>.</p>{% endif %}</section>

<section class=card><div class=card-head><h2>Glucose data</h2><a href="{{ url_for('upload') }}">Upload</a></div>
{% if latest %}<p{% if stale %} class=problem{% endif %}>Newest reading {{ latest|wall }}.
{% if stale %}Glucose comes from Clarity exports, so <a href="{{ url_for('upload') }}">upload a new Clarity CSV and PDF</a> to bring it up to date.{% endif %}</p>
{% if week and week.readings %}<p class=muted>Latest 7 days: mean {{ week.mean_mg_dl }} mg/dL, GMI {{ week.gmi_pct }}%,
{{ week.time_70_140_pct }}% in 70 to 140. <a href="{{ url_for('charts_page', tab='glucose') }}">Glucose charts</a></p>{% endif %}
{% else %}<p>No glucose readings yet. <a href="{{ url_for('upload') }}">Upload a Clarity export</a>.</p>{% endif %}</section>

<section class=card><div class=card-head><h2>Recent doses</h2><a href="{{ url_for('dose') }}">Log a dose</a></div>
{% if recent %}<ul class=plain>{% for d in recent %}<li>{{ d.drug }}{{ ', ' ~ d.dose_mg ~ ' mg' if d.dose_mg else '' }}
<span class=muted>{{ d.ts|wall(false) }}</span></li>{% endfor %}</ul>
<p><a href="{{ url_for('dose') }}">See all doses</a></p>
{% else %}<p>No doses in the last 60 days. <a href="{{ url_for('dose') }}">Log a dose</a>.</p>{% endif %}</section>

<section class=card><div class=card-head><h2>Recent uploads</h2><a href="{{ url_for('upload') }}">See all</a></div>
{% if uploads %}<ul class=plain>{% for u in uploads %}<li><span class="light {{ 'ok' if u.status == 'ok' else 'error' }}">{{ kinds.get(u.kind, u.kind) }}</span>
<span class=muted>{{ u.uploaded_at|local(false) }}{% if u.status != 'ok' %}, <strong>failed</strong>{% endif %}</span><br><small>{{ u.filename ~ ': ' if u.filename else '' }}{{ u.summary if u.status == 'ok' else u.error }}</small></li>{% endfor %}</ul>
{% else %}<p>No uploads yet. <a href="{{ url_for('upload') }}">Upload a Clarity export or lab results</a>.</p>{% endif %}</section>

<section class=card><div class=card-head><h2>Seeing a clinician?</h2><a href="{{ url_for('readout') }}">Readout</a></div>
<p>The Readout puts your last 30, 90 or 180 days on one printable page: glucose, meals, weight, blood pressure, sleep,
activity, doses and labs, each compared with the period before.</p></section>
</div>"""


DOSE_LIGHT = {"ok": "ok", "due": "stale", "overdue": "error"}
DOSE_WORD = {"ok": "On track", "due": "Due now", "overdue": "Overdue"}
HEADS_UP_CHOICES = [(15, "15 minutes"), (60, "1 hour"), (180, "3 hours"), (720, "12 hours"), (1440, "1 day")]
OVERDUE_CHOICES = [("", "No overdue reminder"), ("1", "1 hour after"), ("2", "2 hours after"), ("4", "4 hours after"),
                   ("8", "8 hours after"), ("12", "12 hours after"), ("24", "1 day after")]

# The schedule form, for a new schedule (s is none), a suggestion or an existing one.
NEW_SCHEDULE = {"id": None, "drug": "", "pattern": "daily", "every_n_days": None, "weekday": None, "time_of_day": "08:00",
                "dose_mg": None, "remind_before": [60], "overdue_after_hours": 4, "show_name": False, "active": True, "notes": ""}

# The schedule form, for a new schedule (NEW_SCHEDULE) or an existing one.
SCHEDULE_FORM = """{% macro schedule_form(s) %}
<form method=post action="{{ url_for('dose_schedule') }}" class=editor><input type=hidden name=csrf value="{{ csrf }}">
{% if s.id %}<input type=hidden name=id value="{{ s.id }}"><input type=hidden name=has_active value=1>{% endif %}
<label>Medication<br><input name=drug value="{{ s.drug }}" list=meds required size=20></label>
<label>Repeats<br><select name=pattern>{% for v, t in (('daily', 'Every day'), ('every_n_days', 'Every N days'), ('weekly', 'Every week')) %}
<option value={{ v }}{% if s.pattern == v %} selected{% endif %}>{{ t }}</option>{% endfor %}</select></label>
<label>Every N days<br><input name=every_n_days type=number min=1 max=90 size=4 value="{{ s.every_n_days or '' }}"></label>
<label>Weekday<br><select name=weekday><option value="">Choose</option>{% for d in weekdays %}
<option value={{ loop.index0 }}{% if s.weekday == loop.index0 %} selected{% endif %}>{{ d }}</option>{% endfor %}</select></label>
<label>Time<br><input type=time name=time_of_day value="{{ s.time_of_day }}" required></label>
<label>Dose<br><input name=dose_mg size=6 inputmode=decimal value="{{ s.dose_mg if s.dose_mg is not none else '' }}" placeholder="mg"> mg</label>
<fieldset><legend>Reminders on your phone</legend>
{% for m, t in heads_up %}<label><input type=checkbox name=remind_before value={{ m }}{% if m in s.remind_before %} checked{% endif %}> {{ t }} before</label>{% endfor %}
<br><label>Overdue <select name=overdue_after_hours>{% for v, t in overdue_choices %}
<option value="{{ v }}"{% if (v == '' and s.overdue_after_hours is none) or (v and s.overdue_after_hours is not none and v|float == s.overdue_after_hours) %} selected{% endif %}>{{ t }}</option>{% endfor %}</select></label>
<label><input type=checkbox name=show_name{% if s.show_name %} checked{% endif %}> Show the medication name in notifications</label>
{% if s.id %}<label><input type=checkbox name=active{% if s.active %} checked{% endif %}> Active</label>{% endif %}
</fieldset>
<label>Notes<br><input name=notes size=40 value="{{ s.notes }}" placeholder="Optional"></label><br>
<button>{{ 'Save schedule' if s.id else 'Add schedule' }}</button></form>
{% endmacro %}"""

DOSES = SCHEDULE_FORM + """<h1>Doses</h1>
{% set active = status.schedules|selectattr('active')|list %}
{% if active %}<div class=cards>{% for r in active %}
<section class="card dose-card" data-until="{{ r.seconds_until_next }}" data-since="{{ r.seconds_since_last if r.seconds_since_last is not none else '' }}"
 data-when="{{ r.next_due_text }}">
<div class=card-head><h2>{{ r.drug }}{{ ', ' ~ r.dose_mg ~ ' mg' if r.dose_mg else '' }}</h2>
<span class="light {{ dose_light[r.state] }}">{{ dose_word[r.state] }}</span></div>
<p class=muted>{{ r.description }}</p>
<p class=countdown><span class=until>{{ r.summary }}</span></p>
<p><span class=since>{{ r.since_text }}</span>{% if r.last_dose %} <span class=muted>({{ r.last_dose|wall(false) }})</span>{% endif %}</p>
{% if r.progress is not none %}<div class="meter {{ r.state }}" role=progressbar aria-valuemin=0 aria-valuemax=100
 aria-valuenow="{{ (r.progress * 100)|round|int }}" aria-label="Time from the last dose to the next"><span style="width:{{ (r.progress * 100)|round(1) }}%"></span></div>
<p class=muted>{{ (r.progress * 100)|round|int }}% of the time from the last dose to the next has passed.</p>{% endif %}
<form method=post action="{{ url_for('dose') }}" class=row><input type=hidden name=csrf value="{{ csrf }}">
<input type=hidden name=drug value="{{ r.drug }}"><input type=hidden name=dose_mg value="{{ r.dose_mg if r.dose_mg is not none else '' }}">
<button>Log dose now</button></form>
<details><summary>Change schedule</summary>{{ schedule_form(r) }}
<form method=post action="{{ url_for('dose_schedule_delete', schedule_id=r.id) }}"><input type=hidden name=csrf value="{{ csrf }}">
<button class=link>Delete this schedule</button></form></details>
</section>{% endfor %}</div>
<p class=muted>Due shows from an hour before until two hours after the time, then overdue. The next time counts from the last dose you logged.</p>
{% endif %}

{% for r in status.schedules if not r.active %}<p class=muted>{{ r.drug }}, {{ r.description|lower }}, is paused.
<details><summary>Change schedule</summary>{{ schedule_form(r) }}</details></p>{% endfor %}

{% for g in suggested %}<section class=card><div class=card-head><h2>Suggested for {{ g.drug }}</h2></div>
<p>{{ g.description }}{{ ', ' ~ g.dose_mg ~ ' mg' if g.dose_mg else '' }}, from your last {{ g.based_on_doses }} doses.</p>
<form method=post action="{{ url_for('dose_schedule') }}"><input type=hidden name=csrf value="{{ csrf }}">
<input type=hidden name=drug value="{{ g.drug }}"><input type=hidden name=pattern value="{{ g.pattern }}">
<input type=hidden name=time_of_day value="{{ g.time_of_day }}"><input type=hidden name=every_n_days value="{{ g.every_n_days or '' }}">
<input type=hidden name=weekday value="{{ g.weekday if g.weekday is not none else '' }}"><input type=hidden name=dose_mg value="{{ g.dose_mg or '' }}">
<input type=hidden name=remind_before value=60><input type=hidden name=overdue_after_hours value=4>
<button>Use suggested schedule</button></form></section>{% endfor %}

<details{% if not status.schedules %} open{% endif %}><summary>Add a schedule</summary>
<p class=muted>A schedule shows a countdown here and on the home page, and lets the healthsync app remind you on your phone.</p>
{{ schedule_form(new_schedule) }}</details>

<h2>Log a dose</h2><form method=post><input type=hidden name=csrf value="{{ csrf }}">
<p><label>Medication<br><input name=drug list=meds value="{{ meds[0] if meds else '' }}" placeholder="Medication" size=28 required></label>
<datalist id=meds>{% for m in meds %}<option value="{{ m }}">{% endfor %}</datalist></p>
<p><label>Dose<br><input name=dose_mg size=6 inputmode=decimal placeholder="mg"> mg</label></p>
<p><label>When<br><input type=datetime-local name=when value="{{ now }}" required></label></p>
<p><label>Note<br><input name=note placeholder="Optional" size=40></label></p>
<button>Log dose</button></form>
<p><small>Brand and generic names are saved under one name. A second dose of the same drug within 6 hours is not added twice.</small></p>
<h2>Logged doses</h2>
{% if rows %}<table><tr><th>When</th><th>Drug</th><th>Dose</th><th>Note</th><th>From</th></tr>
{% for d in rows %}<tr><td>{{ d.ts|wall(false) }}</td><td>{{ d.drug }}</td>
<td>{{ d.dose_mg ~ ' mg' if d.dose_mg else '' }}</td><td>{{ d.note }}</td><td>{{ d.source }}</td></tr>{% endfor %}</table>
{% else %}<p>No doses logged yet.</p>{% endif %}
<script>
(function () {
  // Ticks the countdown text once a minute. The server's numbers are the truth; reload for a new state.
  var start = Date.now();
  function unit(n, w) { return n + ' ' + w + (n === 1 ? '' : 's'); }
  function words(sec) {
    sec = Math.abs(Math.floor(sec));
    var d = Math.floor(sec / 86400), h = Math.floor(sec % 86400 / 3600), m = Math.floor(sec % 3600 / 60);
    if (d) return unit(d, 'day') + (h ? ' ' + unit(h, 'hour') : '');
    if (h) return unit(h, 'hour') + (m ? ' ' + unit(m, 'minute') : '');
    return m ? unit(m, 'minute') : 'less than a minute';
  }
  function tick() {
    var gone = (Date.now() - start) / 1000;
    document.querySelectorAll('.dose-card').forEach(function (c) {
      var until = Number(c.dataset.until) - gone, when = c.dataset.when, u = c.querySelector('.until');
      if (until > 0) u.textContent = 'Next dose in ' + words(until) + ', ' + when;
      else if (until > -7200) u.textContent = 'Due now, since ' + when;
      else u.textContent = 'Overdue by ' + words(-until) + ', due ' + when;
      if (c.dataset.since !== '') c.querySelector('.since').textContent = 'Last dose ' + words(Number(c.dataset.since) + gone) + ' ago';
    });
  }
  setInterval(tick, 30000);
})();
</script>"""


# The top of the Meals tab on the Charts page. Meals can also be logged from Claude and the app.
MEAL_LOG = """{% macro fields(m) %}<input type=hidden name=csrf value="{{ csrf }}">
<p><label>What you ate<br><input name=description value="{{ m.description }}" maxlength={{ max_description }} placeholder="Chicken salad with ranch" style="width:100%;box-sizing:border-box" required></label></p>
<div class=row><label>When<br><input type=datetime-local name=when value="{{ m.ts }}" required></label>
<label>Carbs in grams (optional)<br><input name=carbs_g value="{{ '%g' % m.carbs_g if m.carbs_g is not none else '' }}" inputmode=decimal></label></div>{% endmacro %}
<section class=card><div class=card-head><h2>Log a meal</h2></div>
{% macro saved_row(m) %}<li class=saved-meal><form method=post action="{{ url_for('meal_again', meal_id=m.meal_id) }}" class=row>
<input type=hidden name=csrf value="{{ csrf }}"><strong>{{ m.description }}</strong>{% if m.count > 1 %} <span class=muted>· {{ m.count }}×</span>{% endif %}
<input type=hidden name=shown value="{{ now }}"><input type=datetime-local name=when value="{{ now }}" aria-label="When, for {{ m.description }}" required><button>Log again</button></form>
<form method=post action="{{ url_for('saved_meal_hide') }}"><input type=hidden name=csrf value="{{ csrf }}"><input type=hidden name=key value="{{ m.key }}">
<button class=link aria-label="Don't suggest {{ m.description }}">Don't suggest</button></form></li>{% endmacro %}
{% if saved and (saved.meals or saved.hidden) %}{% set now_meals = saved.meals|selectattr('group', 'equalto', saved.group_now)|list %}
<div class=saved-meals><h3>{{ headings[saved.group_now] }}</h3>
{% if now_meals %}<ul class=plain>{% for m in now_meals %}{{ saved_row(m) }}{% endfor %}</ul>{% else %}<p class=muted>None logged yet at this time of day.</p>{% endif %}
{% set others = groups|reject('equalto', saved.group_now)|list %}{% if saved.meals|rejectattr('group', 'equalto', saved.group_now)|list %}
<details><summary>Show {% for g in others %}{{ plurals[g] }}{{ ', ' if not loop.last }}{% endfor %}</summary>{% for g in others %}{% set gm = saved.meals|selectattr('group', 'equalto', g)|list %}{% if gm %}
<h3>{{ headings[g] }}</h3><ul class=plain>{% for m in gm %}{{ saved_row(m) }}{% endfor %}</ul>{% endif %}{% endfor %}</details>{% endif %}
{% if saved.hidden %}<details><summary>Hidden meals</summary><ul class=plain>{% for m in saved.hidden %}<li class=saved-meal><span class=muted>{{ m.description }}</span>
<form method=post action="{{ url_for('saved_meal_unhide') }}"><input type=hidden name=csrf value="{{ csrf }}"><input type=hidden name=key value="{{ m.key }}">
<button class=link aria-label="Suggest again {{ m.description }}">Suggest again</button></form></li>{% endfor %}</ul></details>{% endif %}</div>
<p class=muted>Or log something new.</p>{% endif %}
<form method=post action="{{ url_for('meal_log') }}">{{ fields({'description': '', 'ts': now, 'carbs_g': none}) }}
<p><button>Log meal</button></p></form>
<p class=muted>If the same meal also arrives in a Clarity upload, the two are kept as one. You can also tell Claude what you ate. Each day's totals are in the charts below.</p>
{% if logged %}<details{% if changed %} open{% endif %}><summary>Meals logged here in the last 30 days</summary>
<ul class=plain>{% for m in logged %}<li><strong>{{ m.description }}</strong>
<span class=muted>{{ m.ts|wall(false) }}{% if m.carbs_g is not none %}, {{ '%g' % m.carbs_g }} g carbs{% endif %}</span>
{% if m.est_kcal is not none %}<br><span class=muted>Estimate: {{ '%.0f' % m.est_kcal }} calories, {{ '%.0f' % m.carbs_used_g }} g carbs, {{ '%.0f' % m.est_protein_g }} g protein, {{ '%.0f' % m.est_fat_g }} g fat, {{ '%.0f' % m.est_fiber_g }} g fiber</span>{% endif %}
<details><summary>Change or delete</summary><form method=post action="{{ url_for('meal_change', meal_id=m.id) }}">{{ fields(m) }}
<p><button>Save changes</button></p></form>
<form method=post action="{{ url_for('meal_delete', meal_id=m.id) }}" onsubmit="return confirm('Delete this meal?')"><input type=hidden name=csrf value="{{ csrf }}">
<button class=link>Delete this meal</button></form></details></li>{% endfor %}</ul></details>{% endif %}</section>"""


def create_app() -> Flask:
    settings = get_settings()
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=settings.secret_key,
        SESSION_COOKIE_SECURE=settings.public_url.startswith("https://"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(days=14),
        MAX_CONTENT_LENGTH=MAX_UPLOAD_MB * 1024 * 1024,
    )

    from healthsync import timefmt

    def _as_dt(value):
        if isinstance(value, str) and value:
            try:
                return datetime.fromisoformat(value)
            except ValueError:
                return None
        return value

    app.jinja_env.filters["local"] = lambda v, ago=True: timefmt.fmt(_as_dt(v), with_ago=ago) if v else "never"
    app.jinja_env.filters["wall"] = lambda v, ago=True: timefmt.fmt_wall(_as_dt(v), with_ago=ago) if v else "never"
    app.jinja_env.filters["sparkline"] = sparkline
    app.jinja_env.filters["shortday"] = lambda v: (lambda d: f"{d:%b} {d.day}")(date.fromisoformat(v[:10])) if v else ""
    app.jinja_env.filters["day"] = lambda v: timefmt.day_text(date.fromisoformat(v[:10]) if isinstance(v, str) and v else v)
    log_kinds = uploads.log_kinds()

    def render(body: str, **ctx) -> str:
        ctx.setdefault("csrf", _csrf())  # every form on the page needs it, the login form included
        return render_template_string(
            PAGE, body=render_template_string(body, **ctx), signed_in=_full_session(), csrf=_csrf(), copyright=COPYRIGHT,
            me=session.get("email", ""), is_admin=_full_session() and _is_admin()
        )

    def _is_admin() -> bool:
        # Read from the account, not the session, so a role change shows on the next page.
        user = accounts.get(session["user_id"]) if session.get("user_id") else None
        return bool(user and user.is_admin and not user.dormant)

    def _csrf() -> str:
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(24)
        return session["csrf"]

    def _full_session() -> bool:
        """Signed in with no limit. The short session the app's link opens (scope "passkeys") is not."""
        return bool(session.get("user_id")) and "scope" not in session

    def _signed_in_user(allow_app_link: bool):
        """The session's account, or None when the session must be treated as signed out: no
        account, a dormant one, a password_version that no longer matches (a reset, a password change
        or end_web_sessions), or a limited session where it is not allowed or past its time."""
        user = accounts.get(session["user_id"]) if session.get("user_id") else None
        if user is None or user.dormant or session.get("pwv") != accounts.password_version(user):
            return None
        if "scope" in session:
            from healthsync.passkeys import APP_SCOPE

            until = session.get("until")
            if not allow_app_link or session["scope"] != APP_SCOPE or not isinstance(until, (int, float)) or until <= time.time():
                return None
        return user

    def _require(view, allow_app_link: bool):
        @functools.wraps(view)
        def wrapped(*args, **kwargs):
            if _signed_in_user(allow_app_link) is None:
                session.clear()
                return redirect(url_for("login", next=request.path))
            # Forms send the token as a field, the passkey script (static/passkeys.js) as a header.
            expected = session.get("csrf")
            sent = request.form.get("csrf") or request.headers.get("X-CSRF-Token", "")
            if request.method == "POST" and (not expected or not secrets.compare_digest(sent, expected)):
                abort(400, "Form expired. Reload the page and try again.")
            return view(*args, **kwargs)

        return wrapped

    def login_required(view):
        """A full sign-in. The short session opened by the app's link counts as signed out here."""
        return _require(view, allow_app_link=False)

    def passkeys_login_required(view):
        """For the Passkeys page and its own endpoints: a full sign-in, or the short session the app's
        link opens (web/passkeys_pages.py), until its time runs out."""
        return _require(view, allow_app_link=True)

    @app.before_request
    def bind_user():
        # Every request runs as the signed-in user; queries on personal data are scoped to them.
        from flask import g

        # /api/v1 never reads the cookie: it binds the user from its bearer token (web/api.py).
        uid = None if request.path.startswith("/api/") else session.get("user_id")
        g.user_token = tenancy._current.set(int(uid)) if uid else None

    @app.teardown_request
    def unbind_user(_exc=None):
        from flask import g

        token = g.pop("user_token", None)
        if token is not None:
            tenancy._current.reset(token)

    @app.after_request
    def headers(resp):
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        resp.headers.setdefault("Cache-Control", "no-store")
        return resp

    from werkzeug.exceptions import HTTPException

    @app.errorhandler(HTTPException)
    def http_error(exc: HTTPException):
        # Errors use the site's own page (with its footer) rather than the bare default.
        from markupsafe import escape

        if request.path.startswith("/api/"):
            from healthsync.web.api import error_response

            return error_response(exc.code or 500, exc.name.lower().replace(" ", "_"), exc.description or exc.name)
        return render(f"<h1>{escape(exc.name)}</h1><p>{escape(exc.description or '')}</p>"), exc.code

    @app.get("/healthz")
    def healthz():
        return "ok"

    @app.get("/favicon.ico")
    def favicon():
        return send_from_directory(app.static_folder, "favicon.ico", mimetype="image/vnd.microsoft.icon")

    @app.get("/apple-touch-icon.png")
    @app.get("/apple-touch-icon-precomposed.png")
    def touch_icon():
        return send_from_directory(app.static_folder, "apple-touch-icon.png", mimetype="image/png")

    @app.get("/labs/prompt.md")
    @login_required
    def lab_prompt():
        from healthsync import labs

        return app.response_class(
            labs.guide("csv"),
            mimetype="text/markdown",
            headers={"Content-Disposition": "attachment; filename=healthsync-lab-prompt.md"},
        )

    @app.get("/charts")
    @login_required
    def charts_home():
        return redirect(url_for("charts_page", tab="glucose"))

    @app.get("/charts/<tab>")
    @login_required
    def charts_page(tab: str):
        from healthsync import charts

        if tab not in charts.TABS:
            abort(404)
        with session_scope() as s:
            p = charts.page(s, tab)
            logged = meals.recent(s) if tab == "meals" else []
            saved = saved_meals.saved(s, timefmt.now_local().replace(tzinfo=None)) if tab == "meals" else None
        meal_log = ""
        if tab == "meals":
            meal_log = Markup(render_template_string(
                MEAL_LOG, csrf=_csrf(), logged=logged, changed=request.args.get("changed"), max_description=meals.MAX_DESCRIPTION,
                now=timefmt.now_local().strftime("%Y-%m-%dT%H:%M"), saved=saved, groups=saved_meals.GROUPS,
                headings={"breakfast": "Your breakfasts", "lunch": "Your lunches", "snack": "Your snacks", "dinner": "Your dinners"},
                plurals={"breakfast": "breakfasts", "lunch": "lunches", "snack": "snacks", "dinner": "dinners"}))
        span, synced, specs, empty = p["glucose_span"], p["last_synced"], p["specs"], p["empty_message"]
        return render(
            """<style>body{max-width:960px}</style>
            <link rel=stylesheet href="{{ url_for('static', filename='charts.css') }}">
            <div class=viz-root><h1>Charts</h1>
            <nav class=viz-tabs>{% for k, label in tabs.items() %}<a href="{{ url_for('charts_page', tab=k) }}"{% if k == tab %} class=on aria-current=page{% endif %}>{{ label }}</a>{% endfor %}</nav>
            <p class=viz-updated>{% if span %}Glucose {{ span[0] }} to {{ span[1] }}. {% endif %}{% if synced %}Oura and Garmin last synced {{ synced[:16]|replace('T', ' ') }} UTC.{% endif %}
            Charts redraw from the current data every time this page loads.</p>
            {% if tab == 'labs' %}<p class=viz-updated>To add results, say "Import my lab results into healthsync using the connector" in Claude
            with the healthsync connector added. Without the connector, <a href="{{ url_for('lab_prompt') }}">download the lab prompt</a>
            and upload the CSV Claude makes.</p>{% endif %}
            {{ meal_log }}
            <div id=charts data-empty="{{ empty }}"></div></div>
            <script id=chart-data type="application/json">{{ specs|tojson }}</script>
            <script src="{{ url_for('static', filename='charts.js') }}"></script>""",
            tabs=charts.TABS,
            tab=tab,
            specs=specs,
            span=span,
            synced=synced,
            empty=empty,
            meal_log=meal_log,
        )

    def _meal_form() -> dict:
        f = request.form
        try:
            when = datetime.fromisoformat(f["when"]) if f.get("when") else None
            carbs = float(f["carbs_g"]) if f.get("carbs_g", "").strip() else None
        except ValueError:
            raise meals.MealError("Enter the time as a date and time, and carbs as a number of grams.") from None
        return {"description": f.get("description", ""), "when": when, "carbs_g": carbs}

    @app.post("/meals")
    @login_required
    def meal_log():
        try:
            result = meals.log_and_group(**_meal_form(), source="web")
            flash(result["message"], "err" if result["duplicate"] else "message")
        except meals.MealError as exc:
            flash(f"Could not log that meal. {exc}", "err")
        return redirect(url_for("charts_page", tab="meals"))

    @app.post("/meals/<int:meal_id>")
    @login_required
    def meal_change(meal_id: int):
        try:
            if meals.change_and_group(meal_id, **_meal_form()) is None:
                abort(404)
            flash("Meal changed.", "message")
        except meals.MealError as exc:
            flash(f"Could not change that meal. {exc}", "err")
        return redirect(url_for("charts_page", tab="meals", changed=1))

    @app.post("/meals/again/<int:meal_id>")
    @login_required
    def meal_again(meal_id: int):
        try:
            # A time left as the page showed it means now: the page may have been open for hours.
            sent = request.form.get("when", "")
            when = datetime.fromisoformat(sent) if sent and sent != request.form.get("shown") else None
            result = saved_meals.log_again(meal_id, when, "web")
        except (ValueError, meals.MealError) as exc:
            flash(f"Could not log that meal. {exc}", "err")
            return redirect(url_for("charts_page", tab="meals"))
        if result is None:
            abort(404)
        flash(result["message"], "err" if result["duplicate"] else "message")
        return redirect(url_for("charts_page", tab="meals"))

    def _saved_key() -> str:
        key = request.form.get("key", "")
        if not re.fullmatch(r"[0-9a-f]{64}", key):
            abort(400)
        return key

    @app.post("/meals/saved/hide")
    @login_required
    def saved_meal_hide():
        key = _saved_key()
        with session_scope() as s:
            saved_meals.hide(s, key)
        return redirect(url_for("charts_page", tab="meals"))

    @app.post("/meals/saved/unhide")
    @login_required
    def saved_meal_unhide():
        key = _saved_key()
        with session_scope() as s:
            saved_meals.unhide(s, key)
        return redirect(url_for("charts_page", tab="meals"))

    @app.post("/meals/<int:meal_id>/delete")
    @login_required
    def meal_delete(meal_id: int):
        try:
            with session_scope() as s:
                message = meals.delete(s, meal_id)
        except meals.MealError as exc:
            flash(f"Could not delete that meal. {exc}", "err")
            return redirect(url_for("charts_page", tab="meals"))
        if message is None:
            abort(404)
        flash(message, "message")
        return redirect(url_for("charts_page", tab="meals", changed=1))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        from healthsync.web.passkeys_pages import mark_proved, safe_next

        nxt = safe_next(request.args.get("next"))
        if request.method == "POST":
            expected = session.get("csrf")
            if not expected or not secrets.compare_digest(request.form.get("csrf", ""), expected):
                abort(400, "Form expired. Reload the page and try again.")
            email, ip = request.form.get("email", ""), client_ip(request.headers.get("X-Forwarded-For"), request.remote_addr)
            blocked = throttle.blocked(email, ip)
            # password_sign_in refuses a switched-off account's right password exactly as a wrong one.
            user = None if blocked else accounts.password_sign_in(email, request.form.get("password", ""))
            if user:
                session.clear()
                session.permanent = True
                session.update(user_id=user.id, email=user.email, pwv=accounts.password_version(user))
                mark_proved()
                if accounts.passkey_offer_due(user):
                    return redirect(url_for("passkey_offer", next=nxt))
                return redirect(nxt)
            if blocked:
                flash("Too many attempts. Try again in 15 minutes.", "err")
            else:
                throttle.fail(email, ip)
                flash("That email and password do not match.", "err")
            flash("If you turned off password sign-in, use your passkey or the reset link.", "err")
        return render(
            """<h1>healthsync</h1>
            <p><button type=button data-passkey="signin" data-options-url="{{ url_for('passkey_signin_options') }}"
            data-verify-url="{{ url_for('passkey_signin_verify', next=next) }}" data-csrf="{{ csrf }}" hidden>Sign in with a passkey</button></p>
            <p id="pk-error" class="problem" role="alert" hidden></p>
            <span id="pk-support" hidden></span>
            <p class=muted data-passkey="or" hidden>Or sign in with your email and password</p>
            <form method=post><input type=hidden name=csrf value="{{ csrf }}">
            <p><input type=email name=email placeholder=Email autofocus autocomplete=username required size=32></p>
            <p><input type=password name=password placeholder=Password autocomplete=current-password required size=32></p>
            <button>Sign in</button></form>
            <p class=muted><a href="{{ url_for('forgot') }}">Forgot your password?</a></p>
            <p>New to healthsync? <a href="/signup">Create an account</a></p>
            <p class=problem style="margin-top:28px">{{ notice }} <a href="/disclaimer">Read the disclaimer</a>.</p>
            <script src="/static/passkeys.js"></script>""",
            notice=legal.DISCLAIMER_SHORT, next=nxt,
        )

    @app.post("/logout")
    @passkeys_login_required  # the app's short session can sign out deliberately too
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.get("/")
    @login_required
    def home():
        with session_scope() as s:
            d = queries.dashboard(s)
        links = {"charts/glucose": url_for("charts_page", tab="glucose"), "charts/body": url_for("charts_page", tab="body")}
        return render(
            HOME,
            h=d["highlights"],
            links=links,
            week=d["glucose"]["last_7_days"],
            latest=d["glucose"]["latest_reading"],
            stale=d["glucose"]["stale"],
            status=d["sync"],
            recent=d["recent_doses"],
            uploads=d["recent_uploads"][:5],
            kinds=log_kinds,
            schedule=d["schedule"],
            next_sync=d["next_sync"],
            next_dose=d["next_dose"],
            dose_light=DOSE_LIGHT,
            dose_word=DOSE_WORD,
        )

    @app.route("/upload", methods=["GET", "POST"])
    @login_required
    def upload():
        if request.method == "POST":
            f = request.files.get("file")
            if not f or not f.filename:
                flash("Choose a file first.", "err")
                return redirect(url_for("upload"))
            ok, msg = uploads.handle_upload(f.filename, f.save, request.form.get("kind") or "auto")
            flash(msg, "message" if ok else "err")
            return redirect(url_for("upload"))
        with session_scope() as s:
            recent = queries.upload_history(s, 5)
            fresh = queries.glucose_freshness(s)
        return render(
            """<h1>Upload</h1>
            <form method=post enctype=multipart/form-data>
            <input type=hidden name=csrf value="{{ csrf }}">
            <input type=file name=file id=file accept=".csv,.pdf"><br>
            <select name=kind id=kind><option value=auto>Detect from the file</option>
            {% for k, label in upload_kinds.items() %}<option value={{ k }}>{{ label }}</option>{% endfor %}</select><br>
            <button>Import</button></form>
            <p><small>Files up to {{ max_mb }} MB. Uploading the same file again is safe: nothing is duplicated.</small></p>

            <h2>Glucose and meals (Stelo)</h2>
            <p>Newest reading stored: {{ fresh.latest_reading|wall if fresh.latest_reading else 'none yet' }}.</p>
            <ol><li><b>Clarity CSV export</b>: in Dexcom Clarity on the web, choose Export, pick the date range, and download the CSV.
            It has every glucose reading plus meal times and carbs.</li>
            <li><b>Clarity PDF report</b>: in Clarity, Reports, Daily, the same dates, Download. It adds the meal descriptions the CSV leaves out.
            Upload the CSV first, then the PDF.</li></ol>

            <h2>Lab results</h2>
            <p><b>Best:</b> in Claude with the healthsync connector added, say "Import my lab results into healthsync using the connector".
            Claude reads your portal, reports or spreadsheet and sends the results straight here.</p>
            <p><b>Without the connector:</b> <a href="{{ url_for('lab_prompt') }}">download the lab prompt</a>, give it to Claude with your results,
            and upload the CSV it makes here.</p>

            <h2>Blood pressure</h2>
            <p>Garmin Index BPM readings arrive on their own with the Garmin sync. For clinic readings, ask Claude with the connector to
            "add my clinic blood pressure readings to healthsync".</p>

            <h2>Recent uploads</h2>
            """+UPLOAD_TABLE+"""
            <script>document.getElementById('file').addEventListener('change', function () {
              var n = (this.files[0] || {}).name || '', k = document.getElementById('kind');
              if (/\\.pdf$/i.test(n)) k.value = 'clarity_pdf'; else if (k.value === 'clarity_pdf') k.value = 'auto';
            });</script>""",
            csrf=_csrf(),
            kinds=log_kinds,
            upload_kinds=KINDS,
            max_mb=MAX_UPLOAD_MB,
            uploads=recent,
            fresh=fresh,
        )

    @app.errorhandler(413)
    def too_large(_exc):
        if request.path.startswith("/api/"):
            from healthsync.web.api import too_large as api_too_large

            return api_too_large()
        if _full_session():
            uploads.record_too_large(request.content_length)
            flash(f"That file is larger than the {MAX_UPLOAD_MB} MB limit. Nothing was imported.", "err")
            return redirect(url_for("upload"))
        return "File too large", 413

    @app.route("/dose", methods=["GET", "POST"])
    @login_required
    def dose():
        if request.method == "POST":
            try:
                when = request.form.get("when") or timefmt.now_local().strftime("%Y-%m-%dT%H:%M")
                ts = datetime.fromisoformat(when)
                mg = float(request.form["dose_mg"]) if request.form.get("dose_mg") else None
                with session_scope() as s:
                    result = queries.log_dose(s, request.form["drug"], ts, mg, request.form.get("note", ""), "web")
                flash(result["message"], "err" if result["duplicate"] else "message")
            except (KeyError, ValueError) as exc:
                flash(f"Could not log that dose: {exc}", "err")
            return redirect(url_for("dose"))
        with session_scope() as s:
            rows = list(reversed(queries.doses(s)))[:40]
            status = schedules.status(s, include_inactive=True)
            suggested = [x for x in schedules.suggestions(s) if not x["scheduled"]]
        meds = tenancy.current_profile().medication_list
        return render(
            DOSES,
            csrf=_csrf(),
            rows=rows,
            meds=meds,
            status=status,
            suggested=suggested,
            weekdays=schedules.WEEKDAYS,
            heads_up=HEADS_UP_CHOICES,
            overdue_choices=OVERDUE_CHOICES,
            dose_light=DOSE_LIGHT,
            dose_word=DOSE_WORD,
            new_schedule=NEW_SCHEDULE,
            now=timefmt.now_local().strftime("%Y-%m-%dT%H:%M"),
        )

    def _schedule_form() -> dict:
        f = request.form
        fields = {
            "drug": f.get("drug", ""),
            "pattern": f.get("pattern", "daily"),
            "time_of_day": f.get("time_of_day", ""),
            "every_n_days": int(f["every_n_days"]) if f.get("every_n_days") else None,
            "weekday": int(f["weekday"]) if f.get("weekday") else None,
            "dose_mg": float(f["dose_mg"]) if f.get("dose_mg") else None,
            "notes": f.get("notes", ""),
            "remind_before": [int(m) for m in f.getlist("remind_before")],
            "overdue_after_hours": float(f["overdue_after_hours"]) if f.get("overdue_after_hours") else None,
            "show_name": f.get("show_name") == "on",
        }
        if f.get("has_active"):
            fields["active"] = f.get("active") == "on"
        return fields

    @app.post("/dose/schedule")
    @login_required
    def dose_schedule():
        try:
            fields = _schedule_form()
            with session_scope() as s:
                if request.form.get("id"):
                    saved = schedules.update(s, int(request.form["id"]), **fields)
                    if saved is None:
                        abort(404)
                else:
                    saved = schedules.create(s, **fields)
            flash(f"Saved the schedule for {saved['drug']}, {saved['description'][0].lower() + saved['description'][1:]}.", "message")
        except (ValueError, schedules.ScheduleError) as exc:
            flash(f"Could not save that schedule. {exc}", "err")
        return redirect(url_for("dose"))

    @app.post("/dose/schedule/<int:schedule_id>/delete")
    @login_required
    def dose_schedule_delete(schedule_id: int):
        with session_scope() as s:
            if not schedules.delete(s, schedule_id):
                abort(404)
        flash("Schedule deleted. Logged doses are kept.", "message")
        return redirect(url_for("dose"))

    @app.get("/connections")
    @login_required
    def connections():
        with session_scope() as s:
            c = conn.overview(s)
        return render(
            CONNECTIONS,
            status=c["status"],
            health=c["health"],
            summary=c["summary"],
            connected=c["connected"],
            strava_available=c["strava_available"],
            key_saved=c["garmin_key_saved"] or "",
            libre_guide=c["libre_guide"],
            needs_code=session.get("garmin_code_until", 0) > datetime.now().timestamp() and c["garmin_bp_code_pending"],
            claude=c["claude"],
            assistant_guides=c["assistant_guides"],
            next_sync=c["next_sync"],
            mcp_url=c["mcp_url"],
        )

    @app.post("/connections/garmin-key")
    @login_required
    def garmin_key():
        key = request.form.get("garmin_key", "").strip()
        if key:
            flash(conn.save_garmin_key(key))
        return redirect(url_for("connections") + "#garmin")

    @app.post("/connections/garmin-bp")
    @login_required
    def garmin_bp_login():
        from healthsync.collectors import garmin_bp

        try:
            if request.form.get("action") == "cancel":
                conn.garmin_bp_cancel()
                session.pop("garmin_code_until", None)
            elif request.form.get("action") == "disconnect":
                flash(conn.garmin_bp_disconnect())
            elif "code" in request.form:
                message = conn.garmin_bp_finish(request.form.get("code", ""))
                session.pop("garmin_code_until", None)
                flash(message)
            else:
                result, message = conn.garmin_bp_start(request.form.get("email", ""), request.form.get("password", ""))
                if result == "needs_code":
                    session["garmin_code_until"] = datetime.now().timestamp() + garmin_bp.PENDING_SECONDS
                    message = "Garmin sent you a one-time code. Enter it below to finish signing in."
                flash(message)
        except garmin_bp.LoginError as exc:
            session.pop("garmin_code_until", None)
            flash(str(exc), "err")
        return redirect(url_for("connections") + "#garmin-bp")

    @app.post("/connections/libre")
    @login_required
    def libre_login():
        from healthsync.collectors import libre

        try:
            if request.form.get("action") == "disconnect":
                flash(conn.libre_disconnect())
            else:
                ip = client_ip(request.headers.get("X-Forwarded-For"), request.remote_addr)
                flash(conn.libre_start(request.form.get("email", ""), request.form.get("password", ""), ip))
        except libre.LoginError as exc:
            flash(str(exc), "err")
        return redirect(url_for("connections") + "#libre")

    from healthsync.web import accounts_pages, passkeys_pages, readout_page, visit_report_pages

    accounts_pages.register(app, render, login_required, _csrf)
    passkeys_pages.register(app, render, login_required, passkeys_login_required, _csrf)
    readout_page.register(app, render, login_required)
    visit_report_pages.register(app, render, login_required)

    @app.get("/oauth/oura/start")
    @login_required
    def oura_start():
        from healthsync.collectors import oura

        url, state = oura.authorize_url()
        session["oura_state"] = state
        return redirect(url)

    @app.get("/oauth/oura/callback")
    def oura_callback():
        state = request.args.get("state", "")
        if session.get("oura_state") and state == session.get("oura_state"):
            # Started on the Connections page: the signed-in browser session finishes it.
            session.pop("oura_state", None)
            return _finish_oura_on_web()
        # Started in the app (POST /api/v1/connections/oura/start). This browser may not be the
        # starter's, so nothing is stored here: the code goes back to the app, which finishes
        # with its own token (POST /api/v1/connections/oura/finish).
        if not conn.is_app_oura_state(state):
            abort(400, "State mismatch. Start the Oura connection again.")
        if "code" not in request.args:
            abort(400, request.args.get("error", "No code returned."))
        target = conn.oura_app_return_url(request.args["code"], state)
        resp = app.response_class(
            render_template_string(
                """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
                <title>healthsync</title><body style="font:16px system-ui;max-width:420px;margin:15vh auto;padding:0 16px">
                <h1>Return to the app</h1><p>Oura is ready to connect. <a href="{{ target }}">Open the healthsync app</a> to finish.</p>""",
                target=target),
            status=302, mimetype="text/html")
        resp.headers["Location"] = target
        return resp

    @login_required
    def _finish_oura_on_web():
        if "code" not in request.args:
            abort(400, request.args.get("error", "No code returned."))
        flash(conn.oura_finish(request.args["code"]))
        return redirect(url_for("connections"))

    @app.get("/oauth/strava/start")
    @login_required
    def strava_start():
        from healthsync.collectors import strava

        if not conn.strava_available():
            flash(conn.STRAVA_NOT_AVAILABLE, "err")
            return redirect(url_for("connections"))
        url, state = strava.authorize_url()
        session["strava_state"] = state
        return redirect(url)

    @app.get("/oauth/strava/callback")
    def strava_callback():
        state = request.args.get("state", "")
        if session.get("strava_state") and state == session.get("strava_state"):
            session.pop("strava_state", None)
            return _finish_strava_on_web()
        if not conn.is_app_strava_state(state):
            abort(400, "State mismatch. Start the Strava connection again.")
        if "code" not in request.args:
            return render_template_string(
                """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
                <title>healthsync</title><body style="font:16px system-ui;max-width:420px;margin:15vh auto;padding:0 16px">
                <h1>Strava did not connect</h1><p>{{ message }}</p>""",
                message=conn.STRAVA_REFUSED), 200
        target = conn.strava_app_return_url(request.args["code"], state)
        resp = app.response_class(
            render_template_string(
                """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
                <title>healthsync</title><body style="font:16px system-ui;max-width:420px;margin:15vh auto;padding:0 16px">
                <h1>Return to the app</h1><p>Strava is ready to connect. <a href="{{ target }}">Open the healthsync app</a> to finish.</p>""",
                target=target),
            status=302, mimetype="text/html")
        resp.headers["Location"] = target
        return resp

    @login_required
    def _finish_strava_on_web():
        from healthsync.accounts import PermissionDenied

        if "code" not in request.args:
            flash(conn.STRAVA_REFUSED, "err")
            return redirect(url_for("connections") + "#strava")
        try:
            flash(conn.strava_finish(request.args["code"]))
        except (conn.StravaStateError, PermissionDenied) as exc:
            flash(str(exc), "err")
        return redirect(url_for("connections") + "#strava")

    @app.post("/connections/strava/disconnect")
    @login_required
    def strava_disconnect():
        from healthsync.accounts import PermissionDenied

        try:
            flash(conn.strava_disconnect())
        except PermissionDenied as exc:
            flash(str(exc), "err")
        return redirect(url_for("connections") + "#strava")

    from healthsync.web import api

    app.register_blueprint(api.bp)

    return app
