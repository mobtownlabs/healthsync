---
title: Home
nav_order: 1
---

# healthsync

healthsync gathers your health data from the devices and services you already use, keeps it in one private database, and lets you talk about it with Claude.

> **Use at your own risk.** healthsync is open-source software provided as is, with no warranty. Green Mountain Systems AI Inc. does not guarantee the security or privacy of your data and makes no claim of HIPAA or other privacy-law compliance. Do not assume your health data is safe here. You use it at your own risk. See the [full disclaimer](disclaimer.html).

- **Oura ring.** Sleep, readiness, heart rate variability, overnight heart rate, blood oxygen and workouts.
- **Garmin.** Steps, intensity minutes, VO2 max, the Index scale (weight and body composition), sleep and workouts.
- **Garmin Index BPM.** Blood pressure readings from the cuff.
- **Dexcom Stelo.** Glucose every five minutes and the meals you log, from Clarity exports.
- **FreeStyle Libre.** Glucose every five minutes, through a LibreLinkUp sign-in.
- **Lab results.** From a patient portal, PDF reports or a spreadsheet, loaded by Claude or as a CSV.
- **Medication doses.** Logged on the web or by asking Claude.

Oura and Garmin sync on their own twice a day. Everything else arrives when you upload it or ask Claude to add it.

## What you get

**Charts** for glucose, meals, body and fitness, and labs. Each chart is shaded with healthy ranges from published guidelines or studies, personalised by your age, sex and height, and every range links to its source.

![The glucose charts, with healthy ranges shaded](images/charts-glucose.png)

**Meal analysis.** Claude groups your meal descriptions into foods and estimates their calories and macronutrients, so you can see which foods raise your glucose most and how your eating changes week to week.

![Weekly meal trends](images/charts-meal-trends.png)

**A private connector for your AI assistant.** Add healthsync to Claude, ChatGPT, Gemini, Grok or Meta Muse and ask things like "how did my sleep change after I started running in the mornings?" or "which meals raised my glucose most this month?". Claude reads your data through about twenty tools, and can add lab results, blood pressure readings and doses for you.

**Connections at a glance.** Every source shows a status light, green when it is healthy and red with the fix when it needs attention.

![The Connections page](images/connections.png)

## Two ways to use it

- **You want an account on a server someone runs.** Start with [Getting started](getting-started.html).
- **You want your own server, for noncommercial use.** healthsync runs on one small AWS instance for about $15 to $20 a month. See [Self-hosting](self-hosting.html).

healthsync is not a medical device and does not give medical advice. The healthy ranges are for context; talk to your clinician about what your numbers mean for you.
