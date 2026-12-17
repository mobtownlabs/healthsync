---
title: Operations
nav_order: 6
---

# Operations

For whoever runs the server. Commands run in a Session Manager shell on the instance, from `/opt/healthsync/current/deploy`, unless noted. `dc` below is short for `sudo docker compose --env-file ../.env --profile prod`.

## Sync

Oura and Garmin sync for every account at 8 am and 8 pm in `TIMEZONE`; change the times with `SYNC_TIMES` and redeploy. Each person's Connections page shows the outcome with a status light. To sync now:

```bash
sudo systemctl start healthsync-sync.service
journalctl -u healthsync-sync.service -n 50
```

## Deploys and migrations

Every push to main that passes CI deploys through SSM Run Command. Each deploy rebuilds the containers, rebuilds `.env` from SSM, runs `healthsync migrate`, and reinstalls the timers. Before deploying a change that removes rows, see what the duplicate rules would remove for an account (changes nothing):

```bash
dc run --rm web healthsync --as person@example.com dedupe-report
```

## Backups and restore

A database dump goes to `s3://<bucket>/backups/` every night at 03:41 UTC and is kept 120 days. To restore one into the running database:

```bash
aws s3 cp s3://<bucket>/backups/<file>.sql.gz - | gunzip | dc exec -T db psql -U healthsync healthsync
```

Every deploy takes a backup first and stops if it fails. Take a fresh backup before anything else risky with `sudo bash /opt/healthsync/current/deploy/backup.sh`.

## Accounts

- **Invite someone** on the Admin page.
- **Reset a password** on the Admin page; send the person the link (or it is emailed, with SES set up). A reset also signs that person out of Claude.
- **Create an account from the shell** with `dc run --rm web healthsync create-user --email person@example.com`.
- **Delete an account.** People delete their own on the Profile page. The last admin cannot be deleted.

## Meals

After each Clarity upload, meals are grouped into foods and given nutrition estimates using that person's Anthropic key. To catch up or start over for one account:

```bash
dc run --rm web healthsync --as person@example.com group-meals          # anything not yet done
dc run --rm web healthsync --as person@example.com group-meals --redo   # forget the groups and redo all
```

## Logs

```bash
dc logs -f --since 1h web mcp caddy
journalctl -u healthsync-sync.service -u healthsync-backup.service
```

## Rotating secrets

- **Oura app secret.** Update `/healthsync/config/OURA_CLIENT_SECRET` and run the Deploy workflow.
- **Session key.** Run `aws ssm put-parameter --overwrite --type SecureString --name /healthsync/config/SECRET_KEY --value "$(openssl rand -hex 32)"` and redeploy; everyone signs in again.
- **A person's Garmin key** expires after at most a year; they paste a new one on Connections.
- **Garmin blood pressure** sign-ins can expire or break when Garmin changes its sign-in. The card turns red; the person signs in again there.

## Costs

About $15 to $20 a month for the instance, volume, Elastic IP and S3. SES costs a few cents per thousand emails.
