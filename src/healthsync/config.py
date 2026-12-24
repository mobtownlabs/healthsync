"""Runtime settings, read from environment variables prefixed HEALTHSYNC_."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HEALTHSYNC_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://healthsync:healthsync@localhost:5432/healthsync"
    timezone: str = "UTC"
    # "male" or "female": picks sex-specific lab reference zones. Empty shows only zones that apply to both.
    sex: str = ""
    # For age- and height-based healthy ranges. Birth date as YYYY-MM-DD; height in centimetres.
    birth_date: str = ""
    # Local times for the automatic Oura and Garmin sync, comma-separated (deploy writes the timer).
    sync_times: str = "08:00,20:00"
    height_cm: float = 0.0

    # Personal details stay out of the repo. Set them in a local .env or, on AWS, as SSM
    # parameters under /healthsync/config/ (OWNER_NAME, MEDICATIONS, TIMEZONE).
    owner_name: str = ""
    # Email of the first (admin) account. Migration 0006 creates it from this, the passphrase hash
    # and the personal settings below, and gives it all data that existed before accounts.
    admin_email: str = ""
    # Comma-separated, e.g. "metformin, atorvastatin". Shown to Claude and offered on the dose form.
    medications: str = ""
    # Other names that mean the same drug, "alias=canonical" pairs, comma-separated,
    # e.g. "glucophage=metformin, lipitor=atorvastatin". Doses are stored under the canonical name.
    drug_aliases: str = ""

    # Where OAuth tokens live: "file" for local development, "ssm" on AWS.
    token_store: str = "file"
    token_dir: str = "~/.healthsync/tokens"
    ssm_prefix: str = "/healthsync"
    aws_region: str = "us-east-1"

    oura_client_id: str = ""
    oura_client_secret: str = ""
    oura_redirect_uri: str = "http://localhost:8080/oauth/oura/callback"

    strava_client_id: str = ""
    strava_client_secret: str = ""
    strava_redirect_uri: str = ""  # empty means public_url + /oauth/strava/callback
    # Until true, only owners and admins see the Strava card (Strava limits new apps to one athlete).
    strava_open: bool = False

    # Public base URL of the service, e.g. https://health.example.com
    public_url: str = "http://localhost:8080"
    # Flask session signing key. Generate with `python -c "import secrets; print(secrets.token_hex(32))"`.
    secret_key: str = "dev-only-change-me"
    # scrypt hash of the owner's passphrase, from `healthsync hash-passphrase`. Gates the web UI
    # and the MCP OAuth login. Empty means login is impossible (fail closed).
    owner_passphrase_hash: str = ""
    # Return addresses MCP clients may register besides the known AI assistants' (healthsync.assistants):
    # exact addresses, plus localhost on any port for apps on the person's computer. Anything else is
    # refused at registration and logged by host.
    mcp_allowed_redirects: str = "http://localhost,http://127.0.0.1"
    # Where the healthsync app (client id healthsync-app) may be sent back after sign-in: the app's
    # own scheme, and localhost entries on any port. {PUBLIC_URL}/auth/callback, the app's web build,
    # is always allowed. For Expo Go in development add "exp://", which allows any exp:// address.
    app_allowed_redirects: str = "healthsync://auth/callback,http://localhost,http://127.0.0.1"
    # The operator's Claude API key, used for every account's meal help (SSM ANTHROPIC_API_KEY).
    # Empty turns meal help off. See ai.py.
    anthropic_api_key: str = ""
    # Only "anthropic" for now; ai.client() is where another provider would go.
    ai_provider: str = "anthropic"
    # The model for every meal task, unless the task's own setting below names another.
    meal_tag_model: str = "claude-opus-5-5"
    ai_model_photo: str = ""
    ai_model_text: str = ""
    ai_model_estimate: str = ""
    ai_model_tags: str = ""
    ai_model_nutrition: str = ""
    # Calls to Claude per day for the whole server, all accounts together (each person also has
    # their own limits, ai.LIMITS).
    ai_daily_limit: int = 3000
    # S3 bucket for raw uploads and database backups (set on AWS).
    s3_bucket: str = ""
    # Sender for invite and password reset emails through Amazon SES, e.g. "healthsync <no-reply@example.com>".
    # Empty means no email: the admin copies links by hand.
    email_sender: str = ""
    # Open sign-up emails a code to confirm the address. Without email, sign-up is closed, unless this
    # is set, which shows the code on the page instead. Only for development and the end-to-end tests.
    signup_code_on_page: bool = False
    # Where replies to those emails go, e.g. a support address. Empty sends no Reply-To.
    email_reply_to: str = ""

    @property
    def age(self) -> int | None:
        from datetime import date

        try:
            b = date.fromisoformat(self.birth_date)
        except ValueError:
            return None
        t = date.today()
        return t.year - b.year - ((t.month, t.day) < (b.month, b.day))

    @property
    def medication_list(self) -> list[str]:
        return [m.strip() for m in self.medications.split(",") if m.strip()]

    @property
    def drug_alias_map(self) -> dict[str, str]:
        pairs = (p.split("=", 1) for p in self.drug_aliases.split(",") if "=" in p)
        return {" ".join(a.split()).casefold(): " ".join(c.split()).casefold() for a, c in pairs if a.strip() and c.strip()}

    @property
    def allowed_redirects(self) -> list[str]:
        return [r.strip() for r in self.mcp_allowed_redirects.split(",") if r.strip()]

    @property
    def app_redirects(self) -> list[str]:
        return [r.strip() for r in self.app_allowed_redirects.split(",") if r.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
