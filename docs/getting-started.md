---
title: Getting started
nav_order: 2
---

# Getting started

This page is for someone joining a healthsync server. If you are setting up your own server, start with [Self-hosting](self-hosting.html) and come back here afterwards.

> **Use at your own risk.** healthsync is open-source software provided as is, with no warranty. Green Mountain Systems AI Inc. does not guarantee the security or privacy of your data and makes no claim of HIPAA or other privacy-law compliance. Do not assume your health data is safe here. You use it at your own risk. See the [full disclaimer](disclaimer.html).

## 1. Create your account

On the website, choose **Create an account** on the sign-in page. In the iPhone or Android app, choose **Create an account** on the welcome screen. If someone sent you an invite link, you can open that instead. It works once and expires after seven days.

You need three things:

- your email (some invites are locked to one address)
- a password of at least 12 characters
- your name

You also tick a box agreeing to the [Terms of Use](terms.html) and the [Privacy Policy](privacy-policy.html) and accepting the [disclaimer](disclaimer.html).

healthsync then emails you a 6-digit code. Enter it within 15 minutes to create the account. An invite link skips this step.

healthsync uses Claude to group your meals into foods and estimate their nutrition. That runs on the server's own key, so there is nothing to set up or pay for. Each person has a daily limit on photos, sentences and estimates.

## 2. Fill in your profile

After sign-up on the website you land on the Profile page. The app walks you through these steps instead. Add your sex, birth date, height and time zone. The charts use them to pick healthy ranges for you (for example, HDL cholesterol and body fat ranges differ by sex, and VO2 max ranges by age), and times show in your own time zone.

You can also list your medications and other names for them (a brand and its generic), so doses logged under either name count as one.

## 3. Connect your devices

Open **Connections**. Each source has a card with a status light.

| Light | Meaning |
|---|---|
| Green, Healthy | Connected and syncing. Nothing to do. |
| Amber, Not syncing | Connected, but no successful sync in over a day. |
| Red, Needs fixing | The last sync failed. The card says what to do. |
| Grey, Not connected | Not set up yet. |

- **Oura.** Choose Connect Oura and approve access on Oura's site.
- **Garmin.** In Garmin Connect on the web, open Settings, then Personal API Key, create a key and paste it into the card. Keys last up to a year.
- **Garmin blood pressure.** Garmin's official API does not share blood pressure, so this card signs in to Garmin Connect directly. Enter your Garmin email and password; if Garmin sends you a code, a box appears for it. Your password goes to Garmin and is never saved.
- **FreeStyle Libre.** Abbott's Libre app does not share glucose with Apple Health, so healthsync reads it through LibreLinkUp, Abbott's app for caregivers. The card shows these steps too:
  1. Install LibreLinkUp from the App Store or Google Play. It is Abbott's app for caregivers, separate from the Libre app that reads your sensor.
  2. In LibreLinkUp, create a new account with an email you do not use for the Libre app or LibreView. If it says the email already has an account, use another email. Do not reset the password there, because that can change the password of your Libre app and LibreView too.
  3. In the Libre app, open the menu, then Connected Apps (Share in some countries), then LibreLinkUp, and tap Add Connection. Enter the LibreLinkUp account's email and tap Add.
  4. Open LibreLinkUp, accept the invitation, and accept Abbott's terms if it asks. Your glucose should show there.
  5. Come back to the card and sign in with that LibreLinkUp email and password.

  The LibreLinkUp account must follow only you; healthsync refuses one that follows anyone else. Readings reach LibreLinkUp only while the Libre app runs on your phone, near the sensor and online, and healthsync checks every 5 minutes. LibreLinkUp keeps only 12 hours, so readings start from when you connect. If you change the LibreLinkUp password, or LibreLinkUp asks you to accept new terms, sign in again. The password goes to Abbott once and is never saved. When you are done, check that you can still sign in at libreview.com with your main account. If you cannot, reset that password at libreview.com, then update it in any app or assistant that saved it.

Connecting Oura or saving a Garmin key starts the first sync right away. It loads your last 90 days, which takes a few minutes, and after that new data comes in twice a day. Older history can be loaded by whoever runs the server.

## 4. Upload your glucose data

Stelo readings and meals come from Dexcom Clarity exports. On the **Upload** page:

1. Upload the Clarity **CSV** export (readings and meal times).
2. Upload the Clarity **PDF** report for the same period (it holds the meal descriptions the CSV leaves out).

Uploading the same file again is harmless; nothing is stored twice. After a meal upload, healthsync groups your meals into foods and estimates their nutrition with your API key.

You can also log meals in healthsync itself, on the **Meals** tab of the Charts page, in the app or by telling Claude what you ate. A meal you log in both places is kept as one.

## 5. Add healthsync to your AI assistant

healthsync is an MCP server, so it works with Claude, ChatGPT, Gemini, Grok, Meta Muse and other AI assistants that support MCP connectors. You can connect more than one. Copy the connector address from the **AI assistants** card on your Connections page (it ends in `/mcp`), then add it to your assistant.

- **Claude.** Open Settings, then Connectors, choose **Add custom connector**, name it healthsync and paste the address. It works in claude.ai, the Claude apps, Claude Code and Claude Duet.
- **ChatGPT.** On the web, open Settings, then Apps and Connectors. If there is no **Create** button, turn on Developer mode under Advanced settings. Choose **Create**, name it healthsync, paste the address and pick OAuth. Custom connectors need a paid ChatGPT plan.
- **Gemini.** On gemini.google.com, open Settings, then Connectors, add a custom connector and paste the address.
- **Grok.** On grok.com, open Connectors, choose **New Connector**, then **Custom**, and paste the address.
- **Meta Muse.** Open Settings, then Connectors, and choose **Add custom connector**. If there is no place for the address, ask Muse in a chat to add a custom connector with it.

Each assistant then opens a healthsync sign-in page that names it. Sign in with your healthsync email and password. The same steps are in the app's setup walkthrough and on the Connections page. See [Using Claude with healthsync](using-claude.html) for what to ask; the same questions work in the other assistants.

## Lab results

The easiest route is to ask Claude: "import my lab results into healthsync", then give it your portal pages, PDF reports or a spreadsheet. Claude previews a batch, shows you anything it could not read, then loads the rest. Results already stored are skipped.

Without the connector, download the lab prompt from the Upload page, give it to Claude with your results, and upload the CSV it makes.

## Doses and blood pressure

Log a dose on the **Doses** page or ask Claude ("log my 5 mg dose from this morning"). Doses of the same drug within six hours count as one, so logging twice by mistake is harmless.

To see when the next dose is due, add a schedule on the **Doses** page: every day, every few days, or once a week on a weekday, at a time in your time zone. Each schedule gets a countdown card with the time since your last dose, the next due time and a **Log dose now** button, and the home page shows the next dose. The next due time counts from the dose you last logged, so a dose taken a day late moves the next one too. Once you have logged at least three regular doses, the page suggests a schedule. The healthsync app can remind you on your phone, and Claude can tell you when your next dose is due.

Blood pressure from a clinic visit can go in through Claude too ("add my blood pressure from today's appointment, 128 over 82").

## Your data

On the **Profile** page you can download everything healthsync stores for you as a zip of spreadsheet files, change your password, replace your API key, or delete your account. Deleting removes your data, uploads, connections and Claude's access. The server's nightly backups keep a copy for up to 120 days, after which it is gone for good.

Forgot your password? Use the link on the sign-in page, or ask the person who invited you for a reset link.
