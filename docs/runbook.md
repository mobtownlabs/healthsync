# Setup and operations

## One-time setup (about 30 minutes)

### 1. Deploy the AWS stack

Run this from a terminal that has AWS credentials for your account, such as AWS CloudShell or your laptop with `aws sso login`.

```bash
git clone https://github.com/mobtownlabs/healthsync && cd healthsync/infra
npm ci
npx cdk bootstrap        # once per account and region
npx cdk deploy
```

If the account already has a GitHub OIDC provider, add `-c createGithubOidcProvider=false`. To use your own hostname instead of `<ip>.sslip.io`, add `-c domain=health.example.com` and point an A record at the Elastic IP.

Note the stack outputs: `InstanceId`, `PublicUrl`, `McpUrl`, `Bucket` and `DeployRoleArn`.

### 2. Set the secrets in SSM

The instance creates `POSTGRES_PASSWORD` and `SECRET_KEY` itself. Add the rest with SecureString parameters:

```bash
pip install -e . && healthsync hash-passphrase     # prints scrypt$...
aws ssm put-parameter --type SecureString --name /healthsync/config/OWNER_PASSPHRASE_HASH --value 'scrypt$...'
aws ssm put-parameter --type SecureString --name /healthsync/config/OURA_CLIENT_ID --value '...'
aws ssm put-parameter --type SecureString --name /healthsync/config/OURA_CLIENT_SECRET --value '...'
```

Optionally, add your personal details the same way. They shape what Claude sees and the dose form, and they stay out of the repo:

```bash
aws ssm put-parameter --type SecureString --name /healthsync/config/OWNER_NAME --value 'Your Name'
aws ssm put-parameter --type SecureString --name /healthsync/config/MEDICATIONS --value 'metformin, atorvastatin'
aws ssm put-parameter --type SecureString --name /healthsync/config/TIMEZONE --value 'America/Chicago'
```

For local development, put the same values in `.env` (see `.env.example`).

In the Oura developer app at cloud.ouraring.com/oauth/applications, set the redirect URI to `<PublicUrl>/oauth/oura/callback`.

### 3. Connect GitHub to AWS

In the repo, go to Settings, then Secrets and variables, then Actions, then Variables. Add:

- `AWS_REGION`, for example `us-east-1`
- `DEPLOY_ROLE_ARN`, `INSTANCE_ID` and `DATA_BUCKET`, from the stack outputs

Then go to Actions, open Deploy and choose Run workflow. After that, every green push to main deploys on its own.

### 4. Connect the data sources

1. Open `PublicUrl` and sign in with your passphrase.
2. On the Connections page, choose Connect Oura.
3. Paste your Garmin key. Create it in Garmin Connect on the web under Settings, Personal API Key.
4. On the Upload page, add the Clarity CSV, then the Clarity PDF, then the lab CSV.
5. Backfill history once from a shell on the instance. In the AWS console, go to Systems Manager, Session Manager, and start a session.

   ```bash
   cd /opt/healthsync/current/deploy
   sudo -E docker compose --profile prod run --rm web healthsync oura-sync --start 2024-01-01
   sudo -E docker compose --profile prod run --rm web healthsync garmin-sync --start 2024-01-01
   ```

### 5. Add the connector to Claude

In Claude, go to Settings, then Connectors, then Add custom connector. Use `McpUrl` as the URL. Claude opens the passphrase page, and once you sign in the connector is live in claude.ai, the apps and Duet.

For Claude Code, run:

```bash
claude mcp add --transport http healthsync <McpUrl>
```

## Day to day

- **Sync.** A timer runs `sync-all` every 3 hours. Status shows on the home page and through the `sync_status` tool.
- **Backups.** `deploy/backup.sh` runs nightly to `s3://<bucket>/backups/`. Backups are kept for 120 days.
- **Restore.**

  ```bash
  aws s3 cp s3://<bucket>/backups/<file>.sql.gz - | gunzip | docker compose exec -T db psql -U healthsync healthsync
  ```
- **Logs.**
  - Containers: `docker compose --profile prod logs -f web mcp caddy`
  - Timers: `journalctl -u healthsync-sync`
- **Rotate the passphrase.**
  1. Put a new hash in SSM.
  2. Re-run the Deploy workflow.
  3. Reconnect Claude.
- **Database migrations.** Each deploy runs `healthsync migrate`. Before deploying a migration that removes rows, see what it would remove:

  ```bash
  sudo -E docker compose --profile prod run --rm web healthsync dedupe-report
  ```
- **Meal food groups.** The Meals charts group meals by food using the Claude API. Store a key from console.anthropic.com as `/healthsync/config/ANTHROPIC_API_KEY` (SecureString), redeploy, then tag existing meals once:

  ```bash
  sudo -E docker compose --profile prod run --rm web healthsync group-meals
  ```

  New meals are grouped after each Clarity upload. Only meal descriptions are sent.
- **Lab results.** With the connector added in Claude, ask it to "import my lab results into healthsync". It calls `lab_import_guide`, reads your portal, reports or spreadsheet, previews a batch with `add_lab_results` and then loads the rest. Without the connector, download the lab prompt from the Upload page, give it to Claude with your results, and upload the CSV it makes. Both routes skip results already stored, and imports show in the upload log on the home page.
- **Lab zones.** The Labs charts shade guideline zones from `lab_references.py`. Set `/healthsync/config/SEX` to `male` or `female` so sex-specific zones (HDL, ALT, creatinine, ferritin, testosterone, CK) apply; without it those charts show no zones.
- **Personal ranges.** Set `/healthsync/config/BIRTH_DATE` (YYYY-MM-DD) and `/healthsync/config/HEIGHT_CM` so the Body and fitness charts use age- and height-specific healthy ranges.
- **Blood pressure.** Garmin's Personal API does not share blood pressure, so it comes from Garmin Connect through the unofficial `garminconnect` library. Sign in once from your own terminal (password and MFA are typed there and not stored; tokens go to SSM):

  ```bash
  docker build -t healthsync .
  docker run -it --rm -v ~/.aws:/home/app/.aws:ro -e AWS_REGION=us-east-1 healthsync healthsync garmin-login
  ```

  (`.venv/bin/healthsync garmin-login` works too if your terminal can read the project folder.)

  The 3-hour sync then pulls new readings. If Garmin changes its sign-in, the home page shows a `garmin_bp` error: update the library and run `garmin-login` again. Readings from clinic visits can also be sent by Claude with `add_blood_pressure`.
- **Drug names.** Set `DRUG_ALIASES` in SSM so brand and generic names are stored as one, for example `aws ssm put-parameter --type SecureString --name /healthsync/config/DRUG_ALIASES --value 'glucophage=metformin, lipitor=atorvastatin'`.
- **Garmin key expiry.** Keys last at most a year. Paste a new one on the Connections page.

## Costs

Roughly $15 to $20 a month: t4g.small, a 30 GB gp3 volume, an Elastic IP and a little S3.
