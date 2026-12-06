---
title: Self-hosting
nav_order: 5
---

# Self-hosting

healthsync runs on one small AWS instance. Setup takes about an hour, most of it waiting for AWS. You need an AWS account, a GitHub account (to fork the repo and deploy from it), and Node.js and Python 3.12 on your computer.

The server can hold one person or several. Accounts are invite only: you are the first admin, and you invite anyone else from the Admin page.

## What gets created

The AWS CDK stack in `infra/` creates:

- a VPC with one public subnet, and a security group open only on ports 80 and 443
- a t4g.small instance (arm64) with an Elastic IP, running Postgres, the web app, the MCP server and Caddy in Docker
- an S3 bucket for uploaded files and nightly database backups (kept 120 days)
- SSM parameters for configuration and secrets, and per-user tokens stored as SecureStrings
- a GitHub OIDC role, so GitHub Actions deploys without stored AWS keys
- optionally, an Amazon SES identity for sending invite and password reset email

There is no SSH. You reach the instance through AWS Systems Manager Session Manager.

## 1. Fork and deploy the stack

```bash
git clone https://github.com/<you>/healthsync && cd healthsync/infra
npm ci
npx cdk bootstrap          # once per account and region
npx cdk deploy -c githubRepo=<you>/healthsync -c githubBranch=main
```

Useful context options, which you can also keep in the gitignored `infra/cdk.context.json`:

| Option | Effect |
|---|---|
| `domain` | Your own hostname, for example `health.example.com`. Point an A record at the Elastic IP. Without it the site uses `<ip>.sslip.io`. |
| `emailDomain` | A domain to send email from. The stack creates the SES identity and prints three DKIM records to add to that domain's DNS. |
| `createGithubOidcProvider=false` | If your account already has GitHub's OIDC provider. |

Note the outputs: `InstanceId`, `PublicUrl`, `McpUrl`, `Bucket` and `DeployRoleArn`.

## 2. Configure

The instance makes its own database password and session key. Add the rest as SSM parameters under `/healthsync/config/` (SecureString for anything secret):

```bash
pip install -e . && healthsync hash-passphrase      # prints scrypt$..., your first password's hash
aws ssm put-parameter --type SecureString --name /healthsync/config/OWNER_PASSPHRASE_HASH --value 'scrypt$...'
aws ssm put-parameter --type String --name /healthsync/config/ADMIN_EMAIL --value 'you@example.com'
aws ssm put-parameter --type SecureString --name /healthsync/config/OURA_CLIENT_ID --value '...'
aws ssm put-parameter --type SecureString --name /healthsync/config/OURA_CLIENT_SECRET --value '...'
```

The first deploy creates your admin account from `ADMIN_EMAIL` and that password hash. You can instead create it later with `healthsync create-user --admin`.

| Parameter | Needed | Purpose |
|---|---|---|
| `ADMIN_EMAIL` | Yes | The first admin account |
| `OWNER_PASSPHRASE_HASH` | Yes | That account's first password |
| `OURA_CLIENT_ID`, `OURA_CLIENT_SECRET` | For Oura | From your Oura developer app |
| `TIMEZONE` | No | Time zone of the twice-daily sync schedule (default UTC) |
| `SYNC_TIMES` | No | Sync times, default `08:00,20:00` |
| `ANTHROPIC_API_KEY` | No | Used only for admin accounts that have not saved their own key |
| `EMAIL_SENDER` | No | For example `healthsync <no-reply@example.com>`, once SES is verified |

Each person's own details (sex, birth date, height, time zone, medications) are set on their Profile page, not here.

**Oura app.** Create one at the Oura developer portal with the redirect URI `<PublicUrl>/oauth/oura/callback` and the scopes daily, heartrate, workout, session, spo2, personal, email, tag, heart_health and stress.

## 3. Connect GitHub to AWS

In your fork, open Settings, then Secrets and variables, then Actions, then Variables, and add `AWS_REGION`, `DEPLOY_ROLE_ARN`, `INSTANCE_ID` and `DATA_BUCKET` from the stack outputs. Then run the Deploy workflow once from the Actions tab. After that, every push to main that passes CI deploys itself.

Each deploy builds the containers, runs database migrations, and installs the sync and backup timers.

## 4. Sign in

Open `PublicUrl`, sign in with `ADMIN_EMAIL` and your password, and follow [Getting started](getting-started.html) from step 2. To load history older than a few days:

```bash
# in a Session Manager shell on the instance
cd /opt/healthsync/current/deploy
sudo docker compose --env-file ../.env --profile prod run --rm web healthsync --as you@example.com oura-sync --start 2024-01-01
sudo docker compose --env-file ../.env --profile prod run --rm web healthsync --as you@example.com garmin-sync --start 2024-01-01
```

## 5. Invite people

Open **Admin**, optionally enter their email, and choose Create invite link. Without email set up, copy the link and send it yourself. Each person brings their own Anthropic API key at sign-up.

## Email (optional)

Invites and password resets can be emailed through Amazon SES:

1. Deploy with `-c emailDomain=example.com` and add the three DKIM CNAME records from the stack outputs to your DNS.
2. In the SES console, request production access. New SES accounts can only send to verified addresses until AWS approves it, usually within a day.
3. Set `/healthsync/config/EMAIL_SENDER` and run the Deploy workflow.

Until then everything works; links are shown for you to copy.

## Costs

About $15 to $20 a month for the instance, a 30 GB volume, the Elastic IP and a little S3. Claude usage for meal analysis is billed to each person's own Anthropic key, usually cents a month.
