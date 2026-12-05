# healthsync

A personal health data service. It pulls Oura, Garmin and Dexcom Stelo (CGM) data into Postgres on one small AWS instance. It exposes the data to Claude through a private, OAuth-protected MCP connector, and has a small web page for uploads and logging doses.

| Source | How it arrives |
|---|---|
| Oura | OAuth2 API, every 3 hours |
| Garmin | Personal API key, every 3 hours |
| Stelo glucose and meals | Clarity CSV and PDF uploads |
| Medication doses | Web form, `log_dose` MCP tool or CLI |
| Lab results | CSV upload |

- **Setup and operations:** [docs/runbook.md](docs/runbook.md)
- **Working on the code with Claude Code:** [CLAUDE.md](CLAUDE.md)
