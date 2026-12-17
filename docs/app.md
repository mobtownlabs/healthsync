---
title: The healthsync app
nav_order: 8.6
---

# The healthsync app

The healthsync app runs on iPhone, Android and the web from one codebase. It signs in to your own healthsync server and shows the same data as the website. It lives in [`apps/app`](https://github.com/mobtownlabs/healthsync/tree/main/apps/app) and is published by Green Mountain Systems AI Inc.

The app is in its first version. It is not in the App Store or Google Play yet.

## What it does

- **Home.** How your recent days compare with the weeks before, as tiles with a change, a zone and a small trend line. Then the next scheduled dose, which leads to Doses, and your connections with their status lights, recent uploads, recent doses and the readout. Pull down to refresh.
- **Charts and Meals.** The same charts as the website. Charts has tabs for Glucose, Body and fitness, and Labs. Meals shows the meal charts, then every meal with its glucose response. Tap **Log a meal** to add one, and change or delete the ones you logged. You can type or say the meal, with the time, and several at once, such as "eggs and toast at 8, then a latte at 10". The app shows the meals and times it understood for you to check before saving. After saving, it shows the estimated calories, carbs, protein, fat and fiber, and the day's totals. Use **Previous day** and **Next day** to look back, and **Show each food** for the parts of a meal. You can also use **Take a photo** or **Choose a photo** (on the web, choose a file) and Claude suggests a description for you to check and edit. Nothing is saved until you tap **Log meal**, and what you have already typed is kept. Photos go to Anthropic with your own API key and are not stored by healthsync. The app says so before your first photo. Press and drag on a chart to read its values, and tap **Show the numbers** for the table.
- **Doses.** A countdown card for each medication schedule, with the time since your last dose, when the next one is due (for example "Next dose in 2 days 20 hours, Sunday 8:00 am"), a ring filling toward it, the state in words (on track, due now, overdue) and a **Log dose now** button. Below them, add or change a schedule (every day, every N days or once a week, at a time), and use a schedule suggested from your logged doses. Then log a dose by hand, choosing when with the date and time picker, and see the ones you logged. A second dose of the same medication within 6 hours counts as the same dose, and the app says so.
- **Dose reminders.** On iPhone and Android the app can remind you before a dose, when it is due and once if it is overdue. It explains this first, then asks for permission. Reminders are scheduled on the phone itself, so no push service is involved. They say "Your dose is due" without the medication's name unless you turn on **Show the medication name in notifications** for that schedule. Tapping one opens Doses. The app reschedules them from the server each time it opens, and when you log a dose or change a schedule, so a dose logged on the website or through Claude moves them the next time you open the app. **More** shows whether notifications are on, with a link to the phone's settings. The web version has no reminders.
- **Connections.** Status lights for Oura, Garmin, Garmin blood pressure, Health Connect and Claude. Connect Oura, save your Garmin key, sign in to Garmin Connect with its one-time code, and on Android connect Health Connect.
- **Profile.** Your details, password and Anthropic API key. Export everything as a zip, or delete your account.
- **Admin.** For owners and admins only. People with their roles, invites and the account log.
- **Readout.** The visit readout for a clinician, for the last 30, 90, 180 or 365 days, with the same sections as the website. **Print** opens the print dialog. On iPhone and Android, **Share as PDF** makes the file on the phone and opens the share sheet, and nothing is sent until you choose where. **Visit reports** on the same screen makes a fuller PDF for an appointment. Choose the kind of visit, its date and the period, add your questions, symptoms, goals and labs to request, read what it says, then download it. The server makes the PDF, so it is the same file the website gives. On a phone it opens the share sheet.
- **Upload.** Send a Dexcom Clarity CSV export or PDF report, or a lab results CSV, with the steps for getting each from Clarity. The app shows the upload's progress, what was imported (or that the file was imported before, or why it failed) and your upload history. For lab results the easiest way is to ask Claude with the healthsync connector, see [Using Claude with healthsync](using-claude.md).

On a phone, Home, Charts, Meals and Doses are tabs and everything else is under More. On a wide screen every section is in a sidebar. The app follows your device's light or dark setting and its text size.

### Sending a file from another app

On iPhone, open the CSV or PDF in Files, Mail or Drive, tap Share and choose healthsync. On Android, choose healthsync from Open with or Share. The app opens on the Upload screen with the file ready. Check it is the right file and tap Upload; nothing is sent until you do. On the web, choose the file or drag it onto the upload area.

## Health Connect on Android

On an Android phone the app can read Health Connect, where apps such as Fitbit, Samsung Health, Google Fit, scales and glucose apps share their data. It only reads. It never writes, changes or deletes anything in Health Connect.

### Connecting

Open Connections and tap **Connect Health Connect**. The app says what it will do, then Health Connect asks which types healthsync may read. Every type is optional. Also allow **past data** (so the first sync can go back 90 days instead of 30) and **background access** (so it syncs without being opened). If Health Connect is missing or out of date, the card offers to install or update it from Google Play.

The first sync sends the last 30 days, or 90 with past data allowed. After that the app sends only what is new, when you open it and about every 3 hours in the background. The card shows the types allowed, the last sync and how many records were new, and has **Sync now**. Swiping down on Connections syncs too. While it syncs, the button says Syncing and the card counts the records sent. Keep the app open during the first sync, which can take a few minutes. If it is interrupted, what was sent is saved and the next sync carries on. The status light comes from your server, green while batches keep arriving.

**Disconnect** stops syncing on this phone and forgets where it had got to. Data already sent stays on your server (delete it from Profile if you want). To take back the permissions as well, remove healthsync in Health Connect's settings.

### What is read and why

| Data | Why |
|---|---|
| Steps | Daily step counts for the activity charts and the home page |
| Distance | The distance of each workout |
| Active calories | Daily active energy, and the energy of each workout |
| Total calories | The energy of a workout when the recording app gives no active calories |
| Heart rate | Your lowest and average heart rate overnight. Dense heart rate is reduced to one value per 5 minutes before it is sent |
| Resting heart rate | Resting heart rate trends |
| Heart rate variability | HRV (RMSSD) trends, a recovery measure |
| Sleep | Sleep time and stages |
| Exercise | Workouts, with their type, length, energy and distance |
| Weight, body fat, lean body mass | Body composition trends |
| Blood pressure | Readings for the charts and the visit readout |
| Blood glucose | Meter or CGM readings for the glucose charts and meal responses. Dexcom Stelo writes to Health Connect about 3 hours late, and a later Clarity upload never doubles them |
| Blood oxygen, respiratory rate | Overnight trends |
| VO2 max | Cardio fitness trends |
| Nutrition | Energy, carbohydrate, protein and fat you log, beside your glucose |

The app also shows this list on its own screen, which Health Connect opens from its permission dialog and from Android's privacy settings. When your server has the same measure from Oura, Garmin or Clarity, those come first and Health Connect fills the gaps, as described in [App API](api.md#which-source-wins).

Edits and deletions made in Health Connect after a record was sent are not passed on yet.

## Signing in

Tap **Sign in**. The app opens your server's sign-in page, where you use your healthsync email and password, then returns to the app. The app keeps its sign-in in the phone's secure storage (on the web, only until you close the tab). Signing out ends that session on the server. Your other devices stay signed in.

The app uses the server's JSON API, described in [App API](api.md).

## Running it yourself

See [`apps/app/README.md`](https://github.com/mobtownlabs/healthsync/blob/main/apps/app/README.md) to run it on a phone with a development build or Expo Go, run it in a browser, point it at your server and regenerate its API types.
