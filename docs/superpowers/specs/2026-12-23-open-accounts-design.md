# Open sign-up, and Claude on the operator's key

## Why

Accounts were invite only, and every person had to bring their own Anthropic API key. The owner wants
anyone who has the app (iPhone, Android) or the website to be able to create an account, with no key.
Meal help (photo, sentence, estimate, food tags, nutrition) runs on the owner's Anthropic key for
everyone. Which models and providers to use is decided later, so the code gets one place to change it.

The owner also found that signing out and back in never shows the setup walkthrough again, and that a
new phone is never asked to connect Apple Health or Health Connect.

All of it ships in one release: the website, and new Android and iPhone builds.

## Decisions (owner)

- Open sign-up from the website and both apps. No invite needed.
- The owner's Anthropic key for every account. People can no longer add their own.
- One release for website, Android and iPhone.

## Decisions (mine, for the owner to correct)

- **Email confirmation by code.** Sign-up asks for name, email, password twice and the terms, then
  emails a 6-digit code. The account is created only when the code is entered, so no unconfirmed
  accounts exist and nobody can sign up with someone else's address. The code lives 15 minutes and
  allows 5 tries. When the address already has an account, that address gets an email saying so
  (sign in, or reset the password) and the page looks the same, so the page never says which emails
  have accounts.
- **One sign-up form, on the server** (`/signup`), for the website, the apps and Claude's connector
  sign-in. The apps open it in the same secure browser tab as sign-in, and on success the tab returns
  to the app signed in (the pending OAuth request is completed with the new account). The app never
  handles the password.
- **Entry points.** The website's sign-in page links to it. The `/mcp-login` page (app and Claude)
  links to it, keeping the sign-in request. The app's Welcome screen gets a "Create an account"
  button, which starts the usual sign-in with `prompt=create` so the tab opens on the sign-up form.
- **Fail closed without mail.** Without `EMAIL_SENDER` the sign-up page refuses, unless
  `SIGNUP_CODE_ON_PAGE` is set (local development and the end-to-end tests only), which shows the
  code on the page.
- **Throttles.** Sign-up starts are limited per IP and per email (like sign-in), code tries per
  pending sign-up.
- **Invites stay.** Admins can still send invites; an invite link still creates an account, now with no
  key.
- **Claude in one place** (`src/healthsync/ai.py`): a provider setting (`AI_PROVIDER`, only
  `anthropic` for now) and one model setting per task (photo, text, estimate, tags, nutrition), all
  today's model. Every caller gets its client and model there.
- **Spending limits survive restarts.** Per-person daily limits (photo 30, text 60, estimate 200,
  meal grouping 200 calls) and a server-wide daily limit (`AI_DAILY_LIMIT`, 3000 calls) are counted
  in a new `ai_usage` table (per person, day and task: calls, input and output tokens). It also gives
  the later model decision real numbers. No meal text is stored or logged.
- **Errors.** A refused or out-of-credit operator key is the operator's problem: people see "Meal
  help is not available right now", and the log says why.
- **Saved keys are deleted** by a command with a dry-run count shown to the owner first
  (`healthsync forget-api-keys`).
- **Older app builds keep working.** `/me` keeps `has_api_key` (always true, deprecated);
  `PUT /me/api-key` answers 400 "No key is needed any more".
- **Walkthrough after sign-in.** Right after a sign-in in the app, the walkthrough shows when any step
  is missing, or when this phone has not connected Apple Health or Health Connect. A new account still
  always starts there. Skip and Finish work as now. Reopening the app while signed in does not show it.
- **Terms and Privacy Policy** say anyone may sign up, and that meal text and photos go to Anthropic
  under healthsync's agreement. `TERMS_VERSION` changes. The owner reviews the wording.

## Not in scope

Choosing cheaper models or another provider, CAPTCHA, a waitlist, app links that open invite links in
the app.
