---
title: The healthsync app
nav_order: 8.6
---

# The healthsync app

The healthsync app runs on iPhone, Android and the web from one codebase. It signs in to your own healthsync server and shows the same data as the website. It lives in [`apps/app`](https://github.com/mobtownlabs/healthsync/tree/main/apps/app) and is published by Green Mountain Systems AI Inc.

The app is in its first version. It is not in the App Store or Google Play yet.

## What it does

- **Home.** How your recent days compare with the weeks before, as tiles with a change, a zone and a small trend line. Below them, your connections with their status lights, recent uploads, recent doses and the readout. Pull down to refresh.
- **Charts and Meals.** The same charts as the website. Charts has tabs for Glucose, Body and fitness, and Labs. Meals shows the meal charts, then every meal with its glucose response. Press and drag on a chart to read its values, and tap **Show the numbers** for the table.
- **Doses.** Log a dose and see the ones you logged. A second dose of the same medication within 6 hours counts as the same dose, and the app says so.
- **Connections.** Status lights for Oura, Garmin, Garmin blood pressure and Claude. Connect Oura, save your Garmin key, and sign in to Garmin Connect with its one-time code.
- **Profile.** Your details, password and Anthropic API key. Export everything as a zip, or delete your account.
- **Admin.** For owners and admins only. People with their roles, invites and the account log.
- **Readout and Upload.** The visit readout, and your upload history. Uploading from the app comes in a later version, so use the website for now.

On a phone, Home, Charts, Meals and Doses are tabs and everything else is under More. On a wide screen every section is in a sidebar. The app follows your device's light or dark setting and its text size.

## Signing in

Tap **Sign in**. The app opens your server's sign-in page, where you use your healthsync email and password, then returns to the app. The app keeps its sign-in in the phone's secure storage (on the web, only until you close the tab). Signing out ends that session on the server. Your other devices stay signed in.

The app uses the server's JSON API, described in [App API](api.md).

## Running it yourself

See [`apps/app/README.md`](https://github.com/mobtownlabs/healthsync/blob/main/apps/app/README.md) to run it on a phone with a development build or Expo Go, run it in a browser, point it at your server and regenerate its API types.
