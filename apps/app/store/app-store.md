# App Store and TestFlight

How healthsync gets to iPhones. The App Store listing itself comes later, when the app goes public; this file grows then.

## What exists

| Item                         | Value                                                                                             |
| ---------------------------- | ------------------------------------------------------------------------------------------------- |
| App Store name               | Healthsync Fit Glucose & Sleep ("healthsync" was taken; the name under the icon stays healthsync) |
| Bundle ID                    | `ai.greenmountainsystems.healthsync`                                                              |
| SKU                          | `healthsync-ios`                                                                                  |
| App Store Connect app number | in `eas.json` (`submit.production.ios.ascAppId`), the number public App Store links use           |
| Seller                       | Green Mountain Systems AI Inc.                                                                    |

The App Store Connect API key (App Manager role) and the Key ID, Issuer ID and Team ID are in AWS SSM under `/healthsync/release/`, not under `/healthsync/config/`, which the server copies into its own settings. Nothing about the account is in this repo.

## Building and sending to TestFlight

Every Apple step runs through `store/with-apple-key.sh`, which reads the key from SSM into a private temporary file for that one command and removes it afterwards. From `apps/app`:

```bash
store/with-apple-key.sh npx eas-cli build -p ios -e production --non-interactive --no-wait
store/with-apple-key.sh npx eas-cli submit -p ios --latest --non-interactive
```

Version numbers come from EAS (`appVersionSource: remote`, `autoIncrement`), as on Android, so one `version` in `app.config.ts` and one release note in `store/release-notes/` serve both stores.

The first iPhone build must run once without `--non-interactive`: eas-cli creates the distribution certificate and provisioning profile only in interactive mode. With the key in its environment it signs in to Apple with the key, never a password. Later builds reuse what it stored.

## TestFlight

Internal testers (up to 100 people on the team) get a build in the TestFlight app about 15 to 30 minutes after upload, with no review. External testers need Apple's beta review and are not used yet.

`app.config.ts` sets `usesNonExemptEncryption: false` (the app uses only standard HTTPS), so App Store Connect asks no export compliance question per build.

## Before the App Store

- A demo account for App Review, so the reviewer can see an account with data (anyone can also create an account in the app).
- Account deletion in the app (Profile already has it).
- Privacy labels for the health data and the privacy policy link.
- Apple Health review notes once HealthKit is in.
