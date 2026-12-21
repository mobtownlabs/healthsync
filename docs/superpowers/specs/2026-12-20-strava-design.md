# Strava workouts

Approved by the owner on Dec 20, 2026.

## Intent

Strava is an option for people who do not use Garmin: their runs, rides and other workouts reach healthsync, the app and Claude the same way Garmin's do. People who use both see each session once. Strava's own extras are only worth keeping when they are interesting; the activity name and elevation gain are, segments, kudos and routes are not.

## Goals

- Connect Strava from the app's Connections screen and the website's Connections page, like Oura.
- Workouts from Strava appear wherever workouts appear today: the `workouts` query (MCP `workouts` and `daily_summary`, the visit readout and report, the activity facts), with `strava` in `sources`.
- A session recorded by several sources (Garmin, Strava, Oura, the phone) is one entry.
- Disconnecting removes the Strava tokens and every Strava row.

## Non-goals

- GPS routes, maps, start and end locations, segments, kudos, photos, streams (per-second data).
- Writing anything to Strava.
- Strava webhooks in this version (see Later).
- Steps, sleep, weight: Strava does not have them.

## Anti-goals

- Counting one session twice (the owner's Garmin uploads to Strava, so nearly every Garmin workout has a Strava copy).
- Storing where someone was. Locations are dropped before anything is saved.
- Training any model on Strava data. Owner's reading of Strava's API agreement (Dec 20): showing a person their own data through Claude is allowed, training is not without Strava's permission. healthsync trains nothing.

## Constraints

- Strava API agreement and brand guidelines: data is shown only to its owner (healthsync already scopes every row to its user), "Connect with Strava" uses Strava's button, Strava data carries "Powered by Strava" where it is listed, deleted on disconnect.
- A new Strava API application allows one athlete (its owner) until Strava reviews it. Other users wait for that review, which the owner requests.
- Rate limits are per application (by default 100 read requests per 15 minutes, 1,000 a day). Sync must page sparingly and stop cleanly at a 429.
- Secrets: `STRAVA_CLIENT_ID` and `STRAVA_CLIENT_SECRET` in SSM under `/healthsync/config/` and a local `.env`, never in code. No hostnames in code.
- Access tokens last 6 hours and refresh tokens can rotate: save the new pair before using it, as `oura.py` does.
- Repo is public: tests use made-up activities.

## Approaches

1. **Direct Strava API (chosen by the owner).** OAuth per user, the server pulls activities. Works on any phone and any device that uploads to Strava, without the app open.
2. Through the phone's health store. Strava writes to Apple Health; Health Connect support is unconfirmed. Outside Strava's API agreement, but iPhone only for now and dependent on the app.
3. Rely on Claude's own Strava connector. No healthsync work, but the app and the charts would not see the workouts, and people without Claude's connector get nothing.

## Design

### Connecting

- Mirror Oura's two flows in `connections.py`: the website flow, and the app flow whose state is held on the server (`strava_state` grant tied to the user and app session) with the callback handing the code back to the app (`healthsync://strava/callback`), which finishes with `POST /api/v1/connections/strava/finish`. A shared link cannot connect someone else's Strava.
- Scope `read,activity:read_all`, so workouts marked "Only you" on Strava are included (they are the person's own).
- `GET /connections` reports `strava` connected with its last sync and light, like Oura, plus `strava_available`. (Call) The Strava card shows only when `STRAVA_CLIENT_ID` is set, and until the owner sets `STRAVA_OPEN=true` (after Strava's review) only to owners and admins, so other people never meet Strava's one-athlete refusal. A refusal at the callback still shows a plain message.
- Disconnect: `POST https://www.strava.com/oauth/deauthorize`, then delete the token and all `raw_records` with `source = 'strava'` for the user, even when the deauthorize call fails.
- A refresh refused with 400/401 (the person revoked access on Strava) marks the connection broken with a reconnect message and deletes the Strava rows, as disconnecting does.

### Syncing

- New `collectors/strava.py`: `authorize_url`, `exchange_code`, `access_token`, `sync(session, store, start, end)`.
- `GET /api/v3/athlete/activities?after=<start epoch>&before=<end epoch>&per_page=200`, paging until a short page.
- Each activity is stored in `raw_records` (`source='strava'`, `kind='activity'`, `record_id` = Strava id, `day` = the date of `start_date_local`). (Call) Only listed fields are kept, everything else is dropped before saving: `id`, `name`, `sport_type`, `type`, `start_date`, `start_date_local`, `timezone`, `elapsed_time`, `moving_time`, `distance`, `total_elevation_gain`, `average_heartrate`, `max_heartrate`, `kilojoules`, `external_id`, `manual`, `private`. No map, coordinates, city, athlete, device or gear.
- `jobs.sync_user` runs it with the others (three times a day and on Sync now). The first sync after connecting pulls the last 90 days. (Call) Every later sync pulls the last 14 days, whatever the other sources use, because Strava activities are often uploaded late, renamed or deleted; Strava rows in that window that Strava no longer returns are deleted. That is one or two requests per person per run.
- A 429 stops the run for that user with an amber light and "Strava is busy, the next sync will continue"; rows already pulled are kept.

### Merging (the `workouts` query)

- Add `"workouts": ("garmin", "strava", "oura", *PHONE)` to `SOURCE_PRIORITY`, and have `workouts()` merge in that order, so the order lives in one place.
- Two workouts are one session when either holds:
  - they start within 10 minutes of each other (today's `WORKOUT_MERGE_WINDOW`), or
  - their times overlap by at least half of the shorter one, and their kinds are in the same group (run, ride, walk or hike, swim, strength, other) or one kind is unknown. (Call) So a strength session and an auto-detected walk that overlap stay two.
- (Call) Sources are merged one at a time in priority order. Each new workout is matched against the sessions built so far, using each session's own times (those of its first source), never chained through a lower source.
- A Strava activity whose `external_id` starts with `garmin` is a Garmin upload: it joins the Garmin session that starts nearest within 30 minutes even when the two rules above miss (Garmin and Strava can disagree on start time after a pause). (Call) With no such Garmin session (Garmin not connected, or not synced yet) it is a workout of its own.
- One Strava activity joins at most one session, and one session takes at most one activity per source.
- Each field comes from the first source in the order that has it. Strava adds two fields to every workout row: `name` (the activity's title) and `elevation_gain_m` (`total_elevation_gain`), null when no Strava copy.
- Strava fields used: `sport_type` (activity), `start_date_local`, `moving_time` (duration, (call) like Garmin's figure, so stops are not counted), `distance`, `average_heartrate`, `kilojoules` (as `kcal` only for rides, where Strava's kJ of work is close to kcal burned; otherwise null), `name`, `total_elevation_gain`, `external_id`.
- (Call) Strava's `sport_type` is mapped to Garmin's type keys (`Run` and `TrailRun` to `running`, `Ride` to `cycling`, `VirtualRide` to `virtual_ride`, `WeightTraining` to `strength_training`, `Walk` to `walking`, `Hike` to `hiking`, `Swim` to `lap_swimming`, `Yoga` to `yoga`, and so on), with unknown ones lowercased, so counts by type do not split one sport in two. Every sport type is kept.
- The workout response model in `api_models.py` gains `name` and `elevation_gain_m`.

### Showing it

- (Call) Strava's own "Connect with Strava" button and "Powered by Strava" images, downloaded from Strava's brand guidelines page and committed under `apps/app/assets/strava/` and the website's static folder, as Strava publishes them for apps to use.
- App Connections screen: a Strava card with Strava's "Connect with Strava" button, its state and last sync, "Powered by Strava" under it, and Disconnect.
- Website Connections page: the same.
- Where the app or website lists workouts with `strava` in `sources`, show "Powered by Strava" once under the list.
- `sync_status` (MCP) and the status page list Strava like Oura.

### Owner setup (by the owner, who signs in himself)

1. Create an API application at strava.com/settings/api with the healthsync domain as its Authorization Callback Domain.
2. Put the Client ID and Client Secret into SSM as `/healthsync/config/STRAVA_CLIENT_ID` and `/healthsync/config/STRAVA_CLIENT_SECRET` (Claude gives the commands, never sees the secret).
3. Later, for other users, request Strava's review of the application.

## Later

- A webhook subscription, so new activities and revoked access arrive within minutes rather than at the next sync.
- Calories from the detailed activity endpoint, one call per activity, if rate limits allow.

## Left to the builder

- Names of helpers and the exact copy of messages, within the writing style rules.
- How the overlap rule is computed when one side has no duration (treat as the start-time rule only).
