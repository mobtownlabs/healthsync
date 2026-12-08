# Google Play listing and declarations

Everything Google Play Console asks for, ready to paste. Keep this file in step with the app and the Privacy Policy. Graphics are in `store/graphics/`.

## App details

| Field | Value |
|---|---|
| App name | healthsync |
| Default language | English (United States) |
| App or game | App |
| Free or paid | Free |
| Category | Health & Fitness |
| Tags | Health, Fitness tracking, Nutrition, Diabetes (only if offered) |
| Contact email | support@greenmountainsystems.ai |
| Website | https://mobtownlabs.github.io/healthsync/ |
| Privacy policy URL | https://mobtownlabs.github.io/healthsync/privacy-policy.html |

## Short description (80 characters or fewer)

Your Oura, Garmin, glucose and lab data in one private place, and in Claude.

## Full description (4,000 characters or fewer)

healthsync brings the health data you already collect into one private place, shows how it is changing, and lets you talk about it with Claude.

Bring it together
• Oura ring: sleep, readiness, heart rate variability, overnight heart rate, blood oxygen and workouts
• Garmin: steps, intensity minutes, VO2 max, the Index scale's weight and body composition, and Index BPM blood pressure
• Dexcom Stelo glucose and the meals you log, from Clarity exports you share to the app
• Lab results, medication doses and clinic blood pressure readings

See what is changing
• Home shows your key measures against your own recent baseline, marked better, worse or steady
• Charts for glucose, meals, body and fitness, and labs, shaded with healthy ranges from published guidelines and studies, with every source cited
• Meal analysis groups what you eat into foods and shows which ones raise your glucose most
• A printable readout of the last 30, 90 or 180 days to share with a clinician

Talk about it with Claude
Add healthsync to Claude as a connector and ask questions like "which meals raised my glucose most this month?" or "how did my sleep change when I started running in the morning?". Claude can also add lab results and doses for you.

Private by design
Accounts are invite only. Your data is kept to your account, you can download all of it or delete your account at any time, and meal analysis runs on your own Anthropic API key.

Please read before using
healthsync is not a medical device and does not give medical advice, diagnosis or treatment. Healthy ranges and estimates are for general context; talk to your clinician about your health. healthsync is provided as is by Green Mountain Systems AI Inc., with no guarantee of data security, privacy or compliance with HIPAA or any other law. You use it at your own risk. See the Terms of Use, Privacy Policy and Disclaimer.

## Graphics

| Asset | Requirement | File |
|---|---|---|
| App icon | 512 x 512 PNG | `store/graphics/icon-512.png` |
| Feature graphic | 1024 x 500 PNG or JPEG | `store/graphics/feature-graphic.png` |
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
Data is shared with third parties: No. (Meal descriptions go to Anthropic only with the user's own API key, at the user's direction; Google treats user-initiated transfers and service providers acting for the developer as not "sharing". Recheck this if that changes.)

| Data type | Collected | Shared | Required or optional | Purposes |
|---|---|---|---|---|
| Personal info: Name | Yes | No | Optional | App functionality, Account management |
| Personal info: Email address | Yes | No | Required | Account management, App functionality |
| Health and fitness: Health info | Yes | No | Required | App functionality |
| Health and fitness: Fitness info | Yes | No | Optional | App functionality |
| Files and docs | Yes (Clarity and lab files the user uploads) | No | Optional | App functionality |
| App activity, location, contacts, messages, photos, audio, financial info, device IDs | No | | | |

When the camera meal logging ships, add Photos (optional, app functionality). When Health Connect reading ships, the health and fitness rows already cover it; update the Health Connect declaration.

## Health apps declaration

- The app's health features: activity and fitness tracking; nutrition and weight management; sleep; medical: disease management and monitoring (glucose, blood pressure and lab results the user records)
- Regulated medical device: No. The app is not cleared or approved by the FDA or any other regulator, and says so in the app, the listing and the Terms
- Provides medical advice, diagnosis or treatment: No
- Health Connect: not used by this version. Before the release that reads Health Connect, complete the Health Connect permissions declaration with a reason for each data type read

## Other declarations

- News app: No
- Government app: No
- Financial features: None
- COVID-19 contact tracing or status: No
- Data deletion URL (if asked): https://mobtownlabs.github.io/healthsync/getting-started.html#your-data
