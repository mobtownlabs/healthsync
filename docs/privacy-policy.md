---
title: Privacy Policy
nav_order: 11
---

# Privacy Policy

Effective December 24, 2026. Version 2026-12-24.1.

<!-- Generated from src/healthsync/legal.py by `python -m healthsync.legal --write-docs`. Edit that file, not this one. -->

## Who we are

Green Mountain Systems AI Inc. (“GMS”, “we” or “us”) runs a healthsync server (the “Service”). This policy describes what that Service collects, why, where it goes and how long it is kept.

If you use a healthsync server run by someone else, that server’s operator decides how your data is handled, and this policy does not apply to it. GMS has no access to, or responsibility for, servers it does not run.

In short, we collect what you give the Service and what you connect it to, we use it only to provide the Service to you, and we never sell it or use it for advertising.

## What we collect

Account details. Your email, name, password (stored only as a scrypt hash), time zone, and the profile details you choose to add, such as sex, birth date, height, the medications you list and other names for them. Also who invited you, if someone did, and when you accepted the terms and which version.

Health data from the services you connect. From Oura and Garmin, for example sleep, readiness, activity, workouts, heart rate, heart rate variability, blood oxygen, VO2 max, weight, body composition and blood pressure. We keep both the records each service returns and the tables built from them.

Health data you upload or enter. Dexcom Clarity exports (glucose readings, meals and events), lab results, medication doses, blood pressure readings, the visit details, questions, symptoms, goals and lab requests you add to a visit report, and anything you or an AI assistant add through the connector. The uploaded files themselves are kept too.

Data the Service works out from yours, such as food tags, food groups and estimated nutrition for your meals.

Connection credentials. Sign-in tokens for Oura, your Garmin API key and the tokens it is exchanged for, your Garmin Connect session if you connect blood pressure, and AI assistant connector sign-ins (stored only as hashes). Your Garmin password is passed to Garmin to sign in and is never stored.

Logs. Like most websites, the servers record the network address, time, requested page and browser details of requests, and the results and errors of each sync. Failed sign-in attempts are counted by email and network address to slow down password guessing.

If someone invites you by email, your email address is stored with the invite. When you create an account yourself, your email is used to send you a code that confirms it. What you typed is kept until you enter the code, and deleted within a day if you never do.

Meal help. For each request to describe a photo, read a sentence, or estimate or group a meal, we keep a count of requests and of the amount of text processed, per day. Never what was sent.

## How we use it

We use your data only to provide the Service to you. That means storing it, syncing it, showing it in charts, answering the AI assistants you connect, grouping your meals into foods, sending sign-up codes, invite and password reset emails, and keeping the Service running, secure and fixed.

We do not sell or rent your data, share it for advertising, show ads, or build marketing profiles. GMS does not use your data to train AI models. People who run the Service for GMS can technically reach the database, and they look at personal data only when it is needed to operate, fix or secure the Service, or when the law requires it.

We may disclose data if we believe in good faith that the law, a court order or other legal process requires it, or to protect the rights, property or safety of GMS, its users or others. If GMS is merged, acquired or sells its assets, data may be transferred with the Service, and this policy will continue to apply to it.

## Where it is stored and who processes it

Your data is handled by these services:

- Amazon Web Services, in the United States. The database is on an AWS server with an encrypted disk. Uploaded files and nightly database backups are in a private, encrypted S3 bucket. Tokens and API keys are stored as encrypted SSM SecureString parameters, kept separately for each account. Sign-up codes, invites, password reset links and sign-in notices are emailed through Amazon SES and carry only the code, the link or the notice.
- Anthropic, under our agreement with it. Meal descriptions, and any carb count you logged with a meal, are sent to group meals into foods and estimate nutrition. No dates, glucose readings, names or other data go with them. If you choose to have a meal described from a photo, the photo is sent too, after its location and other metadata are removed. Anything visible in the photo is part of what is sent. The Service does not store the photo, and it keeps the description only if you save the meal. Our agreement with Anthropic governs how it handles what it receives. If what you type or say for a meal in the app names a time or several meals, those words are sent as you wrote them, so that the meals and times can be filled in for you to check.
- The AI assistants you connect, such as Claude, ChatGPT, Gemini, Grok or Meta Muse, when you use the connector. Whatever the healthsync tools return for your questions goes to that assistant. That is governed by your account with the company that runs it and its data settings.
- Oura and Garmin. Only the requests needed to fetch your data, signed with your own credentials.
- Abbott, if you connect FreeStyle Libre. The Service signs in to LibreLinkUp, Abbott's app for caregivers, with the LibreLinkUp account you give it, and reads the glucose readings shared with that account every 5 minutes. Your LibreLinkUp password is sent to Abbott once to sign in and is never stored. Abbott has not published this way of reading the data, so it may stop working if Abbott changes it.
- GitHub. The code and the documentation site (GitHub Pages) are hosted on GitHub. No health data is stored there. Issues you open on the repository are public.
- Dexcom data reaches the Service only in the files you export from Clarity and upload yourself.

## How long we keep it

Your data is kept for as long as your account exists, unless you delete it sooner. Uploaded files are kept with every stored version. Nightly backups are kept for 120 days. Logs are kept only as long as they are needed to run, secure and troubleshoot the Service. Unused invites and reset links expire.

## Downloading and deleting your data

On the Profile page you can download everything the Service stores for you, as a zip of spreadsheet files plus your profile.

Also on the Profile page you can delete your account. That removes your rows in every table, your uploaded files (every stored version), your tokens, AI assistants’ access, and your database views. It cannot be undone. Copies in nightly backups remain for up to 120 days and are then gone.

Deleting your account does not delete copies held by other services, such as your chats with AI assistants, your Anthropic account, Oura, Garmin, Dexcom or Abbott. Manage those with each service. You can also remove healthsync’s access in your Oura, Garmin and AI assistant settings.

## Security

The Service tries to protect your data. Accounts made on the sign-up page confirm their email first, passwords are hashed, every database query is limited to the signed-in person, the SQL tool AI assistants can use is read-only and sees only your own rows, forms are protected against forgery, repeated wrong passwords are slowed, and data is encrypted on disk and in transit.

These are efforts, not guarantees. No system is perfectly secure, and the Service may be breached, misconfigured or fail. As the Terms of Use explain, GMS does not guarantee the security of your data and is not liable for any breach, unauthorized access, loss or disclosure. If the law requires us to tell you about a breach, we will do so as the law requires.

## HIPAA and other laws

GMS is not a HIPAA covered entity or business associate in providing the Service, and will not sign a business associate agreement. Data in the Service should not be assumed to be protected by HIPAA.

GMS makes no representation that the Service complies with HIPAA, the HITECH Act, GDPR, CCPA/CPRA, Washington’s My Health My Data Act, other state health or consumer privacy laws, or any other law. Depending on where you live, you may have rights over your data under local law. You can download and delete your data yourself at any time, and you can contact us about any other request.

## Cookies and tracking

The Service sets one cookie, a signed session cookie that keeps you signed in for up to 14 days and protects forms. It has no other purpose. There are no analytics, advertising or tracking cookies, and no third-party scripts on the Service.

The documentation site is hosted on GitHub Pages, and GitHub may log visits to it under its own privacy policy.

## Children

The Service is only for people 18 or older. We do not knowingly collect data from anyone younger. If we learn that we have, we will delete it.

## Changes to this policy

We may change this policy. The updated policy will be posted on the Service and in the documentation with a new effective date, and a notice will appear on the Service. If you keep using the Service after a change takes effect, the updated policy applies to you.

## Contact

For questions about this policy or your data, or to ask us to do something with your data that the Profile page does not, email privacy@greenmountainsystems.ai. For help using the Service, email support@greenmountainsystems.ai. Report security problems privately to security@greenmountainsystems.ai or through “Report a vulnerability” on the GitHub repository at <https://github.com/mobtownlabs/healthsync>. Do not put health information or other personal details in a public issue.

© 2026 Green Mountain Systems AI Inc.
