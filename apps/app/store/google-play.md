# Google Play listing and declarations

Everything Google Play Console asks for, ready to paste. Keep this file in step with the app and the Privacy Policy. Graphics are in `store/graphics/`. `store/play_upload.py` sends the text, the graphics and test builds to Play; the declarations are filled in by hand.

## App details

| Field              | Value                                                           |
| ------------------ | --------------------------------------------------------------- |
| App name           | healthsync                                                      |
| Default language   | English (United States)                                         |
| App or game        | App                                                             |
| Free or paid       | Free                                                            |
| Category           | Health & Fitness                                                |
| Tags               | Health, Fitness tracking, Nutrition, Diabetes (only if offered) |
| Contact email      | support@greenmountainsystems.ai                                 |
| Website            | https://mobtownlabs.github.io/healthsync/                       |
| Privacy policy URL | https://mobtownlabs.github.io/healthsync/privacy-policy.html    |

## Short description (80 characters or fewer)

Your Oura, Garmin, glucose and lab data in one private place, and in Claude.

## Full description (4,000 characters or fewer)

healthsync brings the health data you already collect into one private place, shows how it is changing, and lets you talk about it with Claude.

Bring it together
• Oura ring: sleep, readiness, heart rate variability, overnight heart rate, blood oxygen and workouts
• Garmin: steps, intensity minutes, VO2 max, the Index scale's weight and body composition, and Index BPM blood pressure
• Dexcom Stelo glucose and the meals you log, from Clarity exports you share to the app
• Health Connect on Android: steps, sleep, heart rate, workouts, weight, blood pressure and glucose from apps that share there. Read only, and you choose what to allow
• Lab results, medication doses and clinic blood pressure readings

See what is changing
• Home shows your key measures against your own recent baseline, marked better, worse or steady
• Charts for glucose, meals, body and fitness, and labs, shaded with healthy ranges from published guidelines and studies, with every source cited
• Meal analysis groups what you eat into foods and shows which ones raise your glucose most
• A printable readout of the last 30, 90 or 180 days to share with a clinician
• Dose schedules with a countdown and optional reminders on your phone

Talk about it with Claude
Add healthsync to Claude as a connector and ask questions like "which meals raised my glucose most this month?" or "how did my sleep change when I started running in the morning?". Claude can also add lab results and doses for you.

Private by design
Accounts are invite only. Your data is kept to your account, you can download all of it or delete your account at any time, and meal analysis runs on your own Anthropic API key.

Please read before using
healthsync is not a medical device and does not give medical advice, diagnosis or treatment. Healthy ranges and estimates are for general context; talk to your clinician about your health. healthsync is provided as is by Green Mountain Systems AI Inc., with no guarantee of data security, privacy or compliance with HIPAA or any other law. You use it at your own risk. See the Terms of Use, Privacy Policy and Disclaimer.

## Graphics

| Asset             | Requirement                     | File                                                                                                                                                                    |
| ----------------- | ------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| App icon          | 512 x 512 PNG                   | `store/graphics/icon-512.png`                                                                                                                                           |
| Feature graphic   | 1024 x 500 PNG or JPEG          | `store/graphics/feature-graphic.png`                                                                                                                                    |
| Phone screenshots | 2 to 8, 9:16, made-up data only | `store/graphics/phone-1-home.png`, `phone-2-glucose-chart.png`, `phone-3-weight-chart.png`, `phone-4-meals.png` (1080 x 1920, from the reviewer account's made-up data) |

## App access (login required)

All features need an account. Google's reviewers need a test account with sample data:

- Username: given in Play Console only (never in this repo)
- Password: given in Play Console only
- Instructions: "Open the app and tap Sign in. Sign in with the email and password above. The account has sample (made-up) glucose, sleep, activity and lab data. Home, Charts, Meals, Doses and More work without connecting any device."

## Ads

The app contains no ads.

## Content rating (IARC questionnaire)

- Category: Utility, productivity, communication or other
- Violence, sexual content, profanity, controlled substances, gambling: none
- Users can interact or exchange content with each other: No
- Shares the user's location: No
- Allows purchases of digital goods: No
- Expected rating: Everyone / PEGI 3

## Target audience

- Age groups: 18 and over only
- Appeals to children: No

## Data safety

Data is encrypted in transit: Yes (HTTPS only).
Users can ask for their data to be deleted: Yes (Profile, Delete account; or privacy@greenmountainsystems.ai).
Data is shared with third parties: No. (Meal descriptions, and photos of meals the user takes or chooses, go to Anthropic only with the user's own API key, at the user's direction; Google treats user-initiated transfers and service providers acting for the developer as not "sharing". Recheck this if that changes.)

| Data type                                                                             | Collected                                         | Shared | Required or optional | Purposes                              |
| ------------------------------------------------------------------------------------- | ------------------------------------------------- | ------ | -------------------- | ------------------------------------- |
| Personal info: Name                                                                   | Yes                                               | No     | Optional             | App functionality, Account management |
| Personal info: Email address                                                          | Yes                                               | No     | Required             | Account management, App functionality |
| Health and fitness: Health info                                                       | Yes                                               | No     | Required             | App functionality                     |
| Health and fitness: Fitness info                                                      | Yes                                               | No     | Optional             | App functionality                     |
| Files and docs                                                                        | Yes (Clarity and lab files the user uploads)      | No     | Optional             | App functionality                     |
| Photos and videos: Photos                                                             | Yes (a photo of a meal the user takes or chooses) | No     | Optional             | App functionality                     |
| App activity, location, contacts, messages, videos, audio, financial info, device IDs | No                                                |        |                      |                                       |

From version 0.2.0 the Android app reads Health Connect, read only. The Health info and Fitness info rows cover it (collected, not shared, optional, App functionality); Health Connect data is never used for advertising, sold or shared. Health info now also includes glucose, blood pressure, nutrition and body measurements read from Health Connect, and Fitness info includes steps, workouts, heart rate, sleep and VO2 max.

The Photos row applies from the first release with photo meal logging. healthsync holds the photo in memory only while it is described and never stores it. Answer No to "processed ephemerally", because Anthropic receives it with the user's own key and may keep it for a time under its own terms. The app explains this, and the user agrees, before the first photo is sent. Location and other metadata are removed on the phone, so Location stays No.

## Camera and photos

- `CAMERA` is the only permission photo meal logging adds. It is asked for when the user presses Take a photo, after a plain explanation, and everything else works without it
- The camera is declared as not required (`plugins/with-optional-camera.js`), so devices without one can install the app
- Choosing a photo uses Android's photo picker and needs no permission. `READ_MEDIA_IMAGES` is not requested, so Play's photo and video permissions declaration does not apply
- `RECORD_AUDIO` is blocked in `app.config.ts`. No video or sound is recorded

## Health apps declaration

- The app's health features: activity and fitness tracking; nutrition and weight management; sleep; medical: disease management and monitoring (glucose, blood pressure and lab results the user records)
- Regulated medical device: No. The app is not cleared or approved by the FDA or any other regulator, and says so in the app, the listing and the Terms
- Provides medical advice, diagnosis or treatment: No
- Health Connect: read only, from version 0.2.0. See the Health Connect declaration below

## Health Connect declaration

Play Console, App content, Health apps, Health Connect permissions. Complete it before the first release that reads Health Connect; approval can take a week, and access reaches Health Connect's servers about a week after that. Keep this list in step with `src/health/catalog.ts` and the manifest permissions in `app.config.ts`.

- Access type: read only. healthsync writes nothing to Health Connect
- Core purpose: healthsync gathers a person's own health and fitness data into their private healthsync account, shows trends against healthy ranges, prepares a readout for their clinician and lets them ask Claude about it
- Privacy policy: https://mobtownlabs.github.io/healthsync/privacy-policy.html, also shown in the app on the screen Health Connect opens from its permission dialog (`/health-connect/privacy`)
- Data use: shown to the person in the app and sent to their own healthsync account over HTTPS. Not sold, not used for advertising, not shared with third parties

| Permission                       | Reason                                                                                         |
| -------------------------------- | ---------------------------------------------------------------------------------------------- |
| `READ_STEPS`                     | Shows daily step counts on the activity charts and the home page                               |
| `READ_DISTANCE`                  | Adds the distance to each workout the person recorded                                          |
| `READ_ACTIVE_CALORIES_BURNED`    | Shows daily active energy on the activity charts and adds energy to each workout               |
| `READ_TOTAL_CALORIES_BURNED`     | Adds energy to a workout when the recording app gave no active calories                        |
| `READ_HEART_RATE`                | Works out the lowest and average overnight heart rate, a recovery measure on the sleep charts  |
| `READ_RESTING_HEART_RATE`        | Shows resting heart rate trends on the charts and the home page                                |
| `READ_HEART_RATE_VARIABILITY`    | Shows heart rate variability (RMSSD) trends, a recovery measure                                |
| `READ_SLEEP`                     | Shows sleep time and sleep stages on the sleep charts and the home page                        |
| `READ_EXERCISE`                  | Lists the person's workouts with their type and length on the fitness charts                   |
| `READ_WEIGHT`                    | Shows weight trends on the body charts                                                         |
| `READ_BODY_FAT`                  | Shows body fat trends on the body charts                                                       |
| `READ_LEAN_BODY_MASS`            | Shows lean mass trends on the body charts                                                      |
| `READ_BLOOD_PRESSURE`            | Shows blood pressure readings on the charts and in the clinician readout                       |
| `READ_BLOOD_GLUCOSE`             | Shows meter or CGM glucose readings on the glucose charts and beside the meals the person logs |
| `READ_OXYGEN_SATURATION`         | Shows overnight blood oxygen trends                                                            |
| `READ_RESPIRATORY_RATE`          | Shows overnight breathing rate trends                                                          |
| `READ_VO2_MAX`                   | Shows cardio fitness (VO2 max) trends on the fitness charts                                    |
| `READ_NUTRITION`                 | Shows logged energy, carbohydrate, protein and fat beside the person's glucose responses       |
| `READ_HEALTH_DATA_HISTORY`       | Fills the charts with up to 90 days from before the person connected, once, on the first sync  |
| `READ_HEALTH_DATA_IN_BACKGROUND` | Syncs about every 3 hours so the charts and Claude are current without opening the app         |

## Other declarations

- News app: No
- Government app: No
- Financial features: None
- COVID-19 contact tracing or status: No
- Data deletion URL (if asked): https://mobtownlabs.github.io/healthsync/getting-started.html#your-data
