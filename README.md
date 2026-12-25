# healthsync

Your Oura, Garmin, continuous glucose, lab and blood pressure data in one private place, with Claude as the way you talk about it.

healthsync pulls data from the devices and services you already use into a Postgres database on a small AWS server, draws charts shaded with researched healthy ranges, and exposes everything to Claude through a private connector. One server can hold several people; accounts are invite only and each person sees only their own data.

> **Use at your own risk.** healthsync is open-source software provided as is, with no warranty. Green Mountain Systems AI Inc. does not guarantee the security or privacy of your data and makes no claim of HIPAA or other privacy-law compliance. Do not assume your health data is safe here. You use it at your own risk. See the [full disclaimer](https://mobtownlabs.github.io/healthsync/disclaimer.html), the [Terms of Use](https://mobtownlabs.github.io/healthsync/terms.html) and the [Privacy Policy](https://mobtownlabs.github.io/healthsync/privacy-policy.html).

**[Read the documentation](https://mobtownlabs.github.io/healthsync/)**

![The glucose charts, with healthy ranges shaded](docs/images/charts-glucose.png)

## What it collects

| Source | What | How it arrives |
|---|---|---|
| Oura ring | Sleep, readiness, HRV, heart rate, blood oxygen, workouts | Oura API, twice a day |
| Garmin | Steps, intensity minutes, VO2 max, Index scale weight and body composition, sleep, workouts | Garmin Personal API, twice a day |
| Garmin Index BPM | Blood pressure | Garmin Connect sign-in, twice a day |
| Dexcom Stelo | Glucose every 5 minutes, logged meals | Clarity CSV and PDF uploads |
| FreeStyle Libre 2 or 3 | Glucose, at most one reading every 5 minutes | LibreLinkUp sign-in, every 5 minutes |
| Lab results | Any analyte, any date | Claude reads your portal or reports, or a CSV |
| Medication doses | Drug, dose, time | Web form or Claude |

## What you get

- **Charts** for glucose, meals, body and fitness, and labs, with healthy ranges from the ADA, AHA and ACC, NCEP, KDIGO, the Endocrine Society, NIH, WHO, CDC and published CGM studies. Ranges are personalised by age, sex and height, and each links to its source.
- **Meal analysis.** Claude groups meal descriptions into foods and estimates calories and macronutrients, so you can see which foods raise glucose most and how eating changes week to week.
- **A connector for Claude, ChatGPT, Gemini, Grok and Meta Muse** (any MCP client) with about twenty tools. Ask "which meals raised my glucose most this month?" or "get me ready for my endocrinology appointment", or have Claude import lab results and log doses.
- **Status at a glance.** Each connection shows a green, amber or red light, with the fix when something breaks.

![Weekly meal trends](docs/images/charts-meal-trends.png)

## Privacy

Each person's data is filtered to their account in every query, and Claude's SQL tool runs as a read-only database role that can only see that person's rows. Tokens and keys are encrypted in AWS SSM, passwords are hashed, and the Garmin password is never stored. Meal analysis runs on each person's own Anthropic API key and sends only meal descriptions. People can export or delete their data from their Profile page. See [Privacy and security](https://mobtownlabs.github.io/healthsync/privacy-security.html).

healthsync is not a medical device and does not give medical advice. These measures are how healthsync tries to protect data; they are not a guarantee (see the disclaimer above).

## Run your own

One t4g.small instance on AWS, deployed with the CDK and GitHub Actions, for about $15 to $20 a month. See [Self-hosting](https://mobtownlabs.github.io/healthsync/self-hosting.html).

```bash
pip install -e ".[dev]" && pytest -q        # local development; see docs/development.md
```

## Documentation

- [Getting started](https://mobtownlabs.github.io/healthsync/getting-started.html), for people invited to a server
- [Using Claude with healthsync](https://mobtownlabs.github.io/healthsync/using-claude.html)
- [Charts and healthy ranges](https://mobtownlabs.github.io/healthsync/charts.html)
- [Self-hosting](https://mobtownlabs.github.io/healthsync/self-hosting.html) and [Operations](https://mobtownlabs.github.io/healthsync/operations.html)
- [Development](https://mobtownlabs.github.io/healthsync/development.html), and [CLAUDE.md](CLAUDE.md) for working on the code with Claude Code

## License

© 2026 Green Mountain Systems AI Inc. healthsync is licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE.md).

- **Free for noncommercial use.** Personal use, hobby projects, research, study, and use by schools, charities, public research and health organizations and government institutions.
- **Commercial use needs a license.** Using healthsync in or for a business, including offering it as a service, requires a separate commercial license from Green Mountain Systems AI Inc. Open an issue on this repository to ask.

Contributions are welcome. By submitting a contribution, you agree that Green Mountain Systems AI Inc. may use and license it under these terms and under its commercial licenses.
