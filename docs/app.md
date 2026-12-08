---
title: The healthsync app
nav_order: 8.6
---

# The healthsync app

The healthsync app runs on iPhone, Android and the web from one codebase. It signs in to your own healthsync server and shows the same data as the website. It lives in [`apps/app`](https://github.com/mobtownlabs/healthsync/tree/main/apps/app) and is published by Green Mountain Systems AI Inc.

The app is in its first version. It is not in the App Store or Google Play yet.

## What it does

- **Home.** How your recent days compare with the weeks before, as tiles with a change, a zone and a small trend line. Then the next scheduled dose, which leads to Doses, and your connections with their status lights, recent uploads, recent doses and the readout. Pull down to refresh.
- **Charts and Meals.** The same charts as the website. Charts has tabs for Glucose, Body and fitness, and Labs. Meals shows the meal charts, then every meal with its glucose response. Press and drag on a chart to read its values, and tap **Show the numbers** for the table.
- **Doses.** A countdown card for each medication schedule, with the time since your last dose, when the next one is due (for example "Next dose in 2 days 20 hours, Sunday 8:00 am"), a ring filling toward it, the state in words (on track, due now, overdue) and a **Log dose now** button. Below them, add or change a schedule (every day, every N days or once a week, at a time), and use a schedule suggested from your logged doses. Then log a dose by hand and see the ones you logged. A second dose of the same medication within 6 hours counts as the same dose, and the app says so.
- **Dose reminders.** On iPhone and Android the app can remind you before a dose, when it is due and once if it is overdue. It explains this first, then asks for permission. Reminders are scheduled on the phone itself, so no push service is involved. They say "Your dose is due" without the medication's name unless you turn on **Show the medication name in notifications** for that schedule. Tapping one opens Doses. The app reschedules them from the server each time it opens, and when you log a dose or change a schedule, so a dose logged on the website or through Claude moves them the next time you open the app. **More** shows whether notifications are on, with a link to the phone's settings. The web version has no reminders.
- **Connections.** Status lights for Oura, Garmin, Garmin blood pressure and Claude. Connect Oura, save your Garmin key, and sign in to Garmin Connect with its one-time code.
- **Profile.** Your details, password and Anthropic API key. Export everything as a zip, or delete your account.
- **Admin.** For owners and admins only. People with their roles, invites and the account log.
- **Readout.** The visit readout for a clinician.
- **Upload.** Send a Dexcom Clarity CSV export or PDF report, or a lab results CSV, with the steps for getting each from Clarity. The app shows the upload's progress, what was imported (or that the file was imported before, or why it failed) and your upload history. For lab results the easiest way is to ask Claude with the healthsync connector, see [Using Claude with healthsync](using-claude.md).

On a phone, Home, Charts, Meals and Doses are tabs and everything else is under More. On a wide screen every section is in a sidebar. The app follows your device's light or dark setting and its text size.

### Sending a file from another app

On iPhone, open the CSV or PDF in Files, Mail or Drive, tap Share and choose healthsync. On Android, choose healthsync from Open with or Share. The app opens on the Upload screen with the file ready. Check it is the right file and tap Upload; nothing is sent until you do. On the web, choose the file or drag it onto the upload area.

## Signing in

Tap **Sign in**. The app opens your server's sign-in page, where you use your healthsync email and password, then returns to the app. The app keeps its sign-in in the phone's secure storage (on the web, only until you close the tab). Signing out ends that session on the server. Your other devices stay signed in.

The app uses the server's JSON API, described in [App API](api.md).

## Running it yourself

See [`apps/app/README.md`](https://github.com/mobtownlabs/healthsync/blob/main/apps/app/README.md) to run it on a phone with a development build or Expo Go, run it in a browser, point it at your server and regenerate its API types.
