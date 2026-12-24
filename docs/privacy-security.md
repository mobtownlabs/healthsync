---
title: Privacy and security
nav_order: 7
---

# Privacy and security

> **Use at your own risk.** healthsync is open-source software provided as is, with no warranty. Green Mountain Systems AI Inc. does not guarantee the security or privacy of your data and makes no claim of HIPAA or other privacy-law compliance. Do not assume your health data is safe here. You use it at your own risk. See the [full disclaimer](disclaimer.html).

This page describes how healthsync tries to protect data. It is a description of the design, not a promise. For what the hosted server collects and how it is used, see the [Privacy Policy](privacy-policy.html). healthsync holds personal health information, so it is built to keep each person's data to themselves and to fail closed when something is missing.

## Where data lives

- **On the server.** Health data is in Postgres on the instance's encrypted volume. Uploaded files and nightly backups are in a private, encrypted S3 bucket.
- **Tokens and keys** (Oura, Garmin, each person's Anthropic key) are SSM SecureString parameters, encrypted with AWS KMS, stored separately for each account.
- **Passwords** are stored only as scrypt hashes. Invite and reset links are stored only as hashes and work once.
- **The Garmin password** is never stored. It is passed to Garmin to sign in, and only the session Garmin returns is kept.

## What leaves the server

- **To Anthropic, under the server's agreement with it.** Meal descriptions, and any carb count you typed, are sent to group meals into foods and estimate their nutrition. No dates, glucose readings, names or other data go with them. If you use a photo to describe a meal in the app, the photo is sent too. The app shrinks it and leaves its location and other metadata on your device, and the server removes them again. The photo is held in memory only, never written to the database, S3 or the logs.
- **To Claude, when you use the connector.** Whatever the tools return for your questions. That is governed by your Claude account's own data settings.
- **To Oura and Garmin.** Only the requests needed to fetch your data.
- **Email** (if set up) carries invite and reset links, nothing else.

## Keeping accounts apart

- Every table of personal data carries the owner's account. Every database query from the app is filtered to the signed-in person automatically, and a query with no signed-in person is refused rather than answered.
- Claude's `run_sql` tool runs as a separate read-only database role that can see only views of the asking person's own rows, with a 10 second time limit. Account and sign-in tables are off limits.
- Each person's AI assistant connector sign-in is tied to their account. Only known assistants' return addresses are accepted at sign-in (Claude, ChatGPT, Gemini, Grok and Meta Muse, see `assistants.py`), so a stranger cannot make a connector link that sends someone's data to their own site.

## Signing in

- Anyone can create an account, and a 6-digit emailed code confirms the address first. Sign-ups are limited per email and per network address.
- Repeated wrong passwords are slowed per email and per network address, so one person's mistakes never lock out anyone else.
- Every form is protected against cross-site request forgery.
- Changing a password signs out other browsers; resetting it also signs Claude out.
- If no password hash is configured, no one can sign in.

## Deleting data

The Profile page deletes an account and everything stored for it: rows in every table, uploaded files (every stored version), tokens and keys, Claude's access and the SQL views. Nightly backups keep a copy for up to 120 days, then it is gone. The Profile page also downloads a full copy of your data first, if you want one.

## Reporting a problem

Please report security issues privately to security@greenmountainsystems.ai, or through GitHub's "Report a vulnerability" on the repository, rather than in a public issue. See [SECURITY.md](https://github.com/mobtownlabs/healthsync/blob/main/SECURITY.md).

For questions about your data or privacy, email privacy@greenmountainsystems.ai. For help, email support@greenmountainsystems.ai.
