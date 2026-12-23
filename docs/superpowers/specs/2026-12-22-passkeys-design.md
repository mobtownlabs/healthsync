# Passkeys

## Intent

healthsync holds health data, so signing in should not rest on a password that can be phished, guessed or reused from another site. Passkeys (WebAuthn) let a person sign in with Face ID, a fingerprint or the device PIN; the server keeps only a public key. The owner chose passkeys over Google or Apple sign-in, with the emailed reset link as the way back in when every device is lost.

## Goals

- "Sign in with a passkey" on both sign-in pages: the website's `/login` and the `/mcp-login` page that the iPhone app, the Android app and Claude's connector all use. One feature covers every way in.
- A Passkeys page on the server where a person adds, names, lists and removes passkeys. The app's Profile opens it in the same secure browser session it uses for sign-in; the website's Profile links to it.
- After a password sign-in with no passkey yet, an offer to add one, which can be skipped.
- A per-person switch to turn off password sign-in once they have at least one passkey.
- Email when a passkey is added or removed, when a reset link is used, and when an admin changes someone's sign-in.
- Recovery by the existing emailed reset link, tightened: one use (already true), a shorter life, it ends every other sign-in (already true), and after a reset the person can add a new passkey.

## Non-goals

- Google or Apple sign-in.
- Native passkey prompts inside the app (option B, rejected below).
- Passkeys for sign-up itself. An invite still creates the account with a password; a passkey is added afterwards.
- Passkeys as a second factor on top of a password.

## Anti-goals

- Locking someone out with no way back. The reset link always works, even with password sign-in switched off; using it signs the person in and lets them add a passkey (and, if they choose, set a password again).
- Weakening either auth path. Both stay fail-closed; throttling stays per email and per IP and covers passkey attempts too.
- A passkey from one account signing in to another, or one user's passkeys visible to another.

## Constraints

- WebAuthn's relying party ID is the host of `PUBLIC_URL`; the origin check uses `PUBLIC_URL`. No hostnames in the repo; local development uses `localhost`.
- Credentials table `passkeys` is `UserOwned`, its unique constraints start with `user_id`, and it goes through an Alembic migration. It stores the credential id, public key, sign count, transports, a name, created and last used times. Never the private key (the server never sees it).
- Challenges are single use, short lived (5 minutes) and bound to the session or the sign-in request.
- `run_sql` must not be able to read `passkeys` (it holds no secret, but it is an auth table, like `oauth_*`).
- The page works in iPhone's ASWebAuthenticationSession and Android's Custom Tabs, and in desktop browsers, where a phone can be used through the browser's QR code.
- UI text follows the house style (no colons or double hyphens as dashes).

## Approaches considered

1. **Passkeys on the server's web pages (chosen).** The sign-in pages and a Passkeys page run WebAuthn in the browser. The apps already sign in through those pages in the phone's own browser, which supports passkeys, so no native code is needed. Cost: adding a passkey from the app opens a browser sheet rather than a native prompt.
2. **Native passkey prompts in the app.** Needs a native library, associated domains on iPhone and Digital Asset Links on Android, and separate testing per platform. Rejected for this round; the web pages stay the one place.
3. **Google or Apple sign-in.** Convenience, not security, and brings Apple's guideline 4.8 pairing and private relay emails. Rejected by the owner.

## Design

- **Server.** A `passkeys.py` module with registration (options, verify) and authentication (options, verify) around a maintained WebAuthn library, the `passkeys` table, and the account changes: `users.password_signin` (on by default), the add and remove emails, and the reset link's life shortened from 24 hours to 1 hour. Endpoints for the browser pages, CSRF-protected on the website and request-bound on `/mcp-login`.
- **Sign-in pages.** Both pages show "Sign in with a passkey" first (discoverable credentials, so no email is typed), then the email and password form. When a person has switched password sign-in off, a correct password is refused with a message pointing to the passkey and the reset link, and counts as a failed attempt.
- **Passkeys page.** Lists passkeys (name, added, last used), adds one (named by the person, with a sensible default such as the device type), renames and removes one, and holds the password sign-in switch (only offered with at least one passkey; removing the last passkey turns password sign-in back on).
- **Offer after a password sign-in.** On the sign-in page, after a password sign-in by someone with no passkey: "Add a passkey for next time", with Not now. Not shown again for 30 days after Not now.
- **App.** Profile gets a Passkeys row that opens the Passkeys page through the app's existing browser sign-in session, then returns to Profile. Nothing else in the app changes.
- **Reset.** The reset page, after a new password is set (or with password sign-in off, after confirming), offers to add a passkey.

## Owner decisions

- **A reset keeps the person's passkeys.** Using the emailed reset link signs out every other browser and app sign-in (as today) and leaves passkeys in place, so a real lost-phone recovery costs nothing. When a reset is used, an email says so, so a reset the person did not ask for is noticed.
- **Admins can help someone who is locked out (for now; may change later).** On the Admin page an owner or admin can remove a person's passkeys and turn that person's password sign-in back on. Each action is written to the account log with who did it, and the person gets an email. An admin never sees or adds a passkey for someone else, and the person still signs in themselves (by password or reset link).

## Builder calls (settled in review, marked as my calls)

- **Opening the Passkeys page from the app.** The app holds a bearer token, but its browser sheet has no web session. The app asks `POST /api/v1/passkeys/session` for a single-use link valid for 2 minutes and bound to the user, and opens it in the sheet. The link starts a short web session for the Passkeys page only.
- **`/mcp-login`.** Passkey challenges are bound to the OAuth `request` id, and success completes the authorization as a password sign-in does. With no email typed, failures are throttled per IP and per credential id.
- **WebAuthn settings.** User verification required, no attestation, synced and device-bound passkeys both allowed, relying party ID from `PUBLIC_URL` (`localhost` in development and the emulator and simulator tests).
- **Sign count.** Refused as a replay only when the stored count is non-zero and the new one is not higher, because synced passkeys report 0.
- **Not now.** Stored on `users` (`passkey_offer_hidden_at`), not a cookie, because the app's sheet keeps no cookies.
- **No email sender configured.** The add and remove emails are skipped and the page says so.
- **Website session.** A passkey sign-in on the website lasts as long as a password one; changing the password sign-in switch bumps `password_version`, which signs out other browsers.
- **Export and deletion.** Account export lists passkeys (names and dates, not keys) and account deletion removes them.
- **Claude's connector.** `/mcp-login` offers the passkey and, unless switched off, the password, the same as the website.

## Testing

- Server tests with a software authenticator: registration and sign-in on both pages, a reset keeping passkeys and sending its notice, an admin removing passkeys and turning password sign-in back on (logged and emailed, members refused), a wrong origin or relying party refused, a replayed challenge refused, a sign count going backwards refused, another user's credential refused, throttling counts passkey failures, password refused when switched off, the reset link still recovers, emails sent on add and remove, `run_sql` cannot read `passkeys`, and the migration matches the models.
- The Android emulator and iPhone simulator tests add a passkey and sign in with it (both simulators support passkeys with an enrolled test biometric).
- The owner adds a passkey on their own phones through TestFlight and Play internal testing.

## Left to the builder

The WebAuthn library (prefer the maintained `webauthn` package from Duo Labs if it fits), page layout within the existing styles, the exact default passkey names, and how the emulator and simulator tests enrol a biometric.
