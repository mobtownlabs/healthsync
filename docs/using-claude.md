---
title: Using Claude with healthsync
nav_order: 3
---

# Using Claude with healthsync

Once the connector is added (see [Getting started](getting-started.html#5-add-healthsync-to-claude)), Claude can read your data and add to it. Each person's connector sees only their own account.

## Things to ask

- "Summarize my last two weeks: glucose, sleep, activity and weight."
- "Which meals raised my glucose most this month? Group them by food."
- "Are my meals getting better week to week? Line up my calories with my weight."
- "Did my HRV change on days after a hard workout?"
- "Show my LDL and HbA1c over the years and what the guidelines say."
- "Import my lab results from these PDFs."
- "Log my 5 mg dose from Sunday at 8 am."
- "Get me ready for my endocrinology appointment: the last 90 days of glucose, meals, weight and labs."

Claude starts by reading your profile (age, sex, time zone and medications), so its answers fit you.

## The tools

Read-only tools are marked so Claude can use them without asking each time. Tools that add, change or delete data say so.

| Tool | What it does |
|---|---|
| `my_profile` | Your time zone, age, sex, height and medications |
| `daily_summary` | One day across every source |
| `glucose_summary` | Mean, GMI, time in range and variability for a period |
| `glucose_trend` | Glucose statistics per day or week |
| `glucose_by_hour` | Glucose by hour of day, with percentiles |
| `meal_responses` | Each meal with the glucose before, its 2-hour peak and rise, plus estimated calories and macronutrients |
| `meal_trends` | Meals per day, week or month: calories, carbs, protein, fat and fiber per logged day, and how glucose responded |
| `nutrition_by_day` | Total calories, carbs, protein, fat and fiber for each day with a logged meal |
| `sleep_recovery` | Oura sleep, readiness, HRV, heart rate and temperature per night |
| `activity` | Steps, active calories, stress and resting heart rate per day |
| `workouts` | Workouts from Oura and Garmin, merged |
| `body_and_fitness` | Weight, body fat, VO2 max and HRV |
| `blood_pressure` | Blood pressure readings |
| `medication_doses` | Logged doses |
| `dose_schedule` | Each medication schedule with the last dose, the next due time and whether it is due or overdue, for "when is my next dose?" |
| `lab_results` | Lab results, with reference ranges and flags |
| `visit_readout` | The last 90 days (or any number of days) in one summary for a doctor's visit, compared with the period before. The same readout prints from the Readout page on the website |
| `make_visit_report` | Makes or revises a PDF report for a doctor's visit, with your questions, symptoms, goals and labs to request (adds a report) |
| `sync_status` | When each source last synced, and any problem |
| `upload_history` | Recent uploads and imports |
| `run_sql` | A read-only SQL query over your own data, for questions no other tool answers |
| `log_dose` | Adds a dose (adds data) |
| `log_meal` | Adds a meal from what you tell Claude, or from its description of a photo you share. The photo itself is never sent to healthsync or stored (adds data) |
| `change_meal` | Corrects the description, time or carbs of a meal logged in healthsync, and estimates it again when the description changes (changes data) |
| `delete_meal` | Deletes a meal logged in healthsync, after checking with you which one (deletes data) |
| `add_blood_pressure` | Adds blood pressure readings (adds data) |
| `lab_import_guide` | How to turn lab reports into rows for `add_lab_results` |
| `add_lab_results` | Adds lab results, with a dry run to preview first (adds data) |

## A report for a doctor's visit

Ask Claude something like "make a report for my cardiology visit on Friday". Claude asks what you want from the visit, your questions, any symptoms and the labs you would like, then makes the report and gives you a link to the PDF. The link opens only when you are signed in to healthsync, so download the file to send or print it.

healthsync writes the figures, chart titles and bullets itself from your data. Claude may add an opening paragraph and notes, which the report marks as added and not checked by healthsync. Read the report before you share it. It describes your data and is not a diagnosis. You can change or delete reports on the website (Readout, then Make a visit report) or in the app (Readout, then Visit reports).

## Things to know

- **Meal estimates are estimates.** Calories and macronutrients come from Claude reading short meal descriptions. They are good for trends, not for counting. A carb count you logged always wins.
- **Photos of meals.** You can share a photo with Claude and ask it to log the meal, or use the photo buttons on the Meals screen of the healthsync app, which need your Anthropic API key. Either way only the description is kept, so check that it names what you ate.
- **Logged meals only.** Intake figures cover the meals you logged. If you skip logging some meals, per-day totals drop; the per-meal figures stay steady.
- **New tools.** When healthsync gains tools, remove and re-add the connector in Claude so it sees them.
- **Revoking access.** Remove the connector in Claude. Resetting your healthsync password also signs Claude out.
