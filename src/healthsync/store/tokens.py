"""OAuth token storage.

Oura rotates refresh tokens: each refresh returns a new refresh token and the old one stops
working. Every refresh must therefore be saved before the access token is used, or the
service locks itself out and needs a fresh browser login.
"""

import json
import os
from pathlib import Path
from typing import Protocol

from healthsync.config import get_settings


class TokenStore(Protocol):
    def load(self, name: str) -> dict | None: ...

    def save(self, name: str, tokens: dict) -> None: ...


class FileTokenStore:
    """Local development: one JSON file per provider, readable only by the owner."""

    def __init__(self, directory: str | Path):
        self.directory = Path(directory).expanduser()
        self.directory.mkdir(parents=True, exist_ok=True)
        os.chmod(self.directory, 0o700)

    def _path(self, name: str) -> Path:
        return self.directory / f"{name.replace('/', '__')}.json"

    def delete(self, name: str) -> None:
        self._path(name).unlink(missing_ok=True)

    def load(self, name: str) -> dict | None:
        path = self._path(name)
        return json.loads(path.read_text()) if path.exists() else None

    def save(self, name: str, tokens: dict) -> None:
        path = self._path(name)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(tokens))
        os.chmod(tmp, 0o600)
        tmp.replace(path)


class SsmTokenStore:
    """On AWS: SecureString parameters, read and written through the instance role."""

    def __init__(self, prefix: str, region: str):
        import boto3

        self.prefix = prefix.rstrip("/")
        self.client = boto3.client("ssm", region_name=region)

    def _name(self, name: str) -> str:
        return f"{self.prefix}/tokens/{name}"

    def load(self, name: str) -> dict | None:
        try:
            resp = self.client.get_parameter(Name=self._name(name), WithDecryption=True)
        except self.client.exceptions.ParameterNotFound:
            return None
        return json.loads(resp["Parameter"]["Value"])

    def delete(self, name: str) -> None:
        try:
            self.client.delete_parameter(Name=self._name(name))
        except self.client.exceptions.ParameterNotFound:
            pass

    def save(self, name: str, tokens: dict) -> None:
        self.client.put_parameter(
            Name=self._name(name), Value=json.dumps(tokens), Type="SecureString", Overwrite=True,
            # Standard parameters hold 4 KB. A paused Garmin sign-in (its cookies) can be larger;
            # intelligent tiering moves only those to the advanced tier.
            Tier="Intelligent-Tiering",
        )


def get_token_store() -> TokenStore:
    settings = get_settings()
    if settings.token_store == "ssm":
        return SsmTokenStore(settings.ssm_prefix, settings.aws_region)
    return FileTokenStore(settings.token_dir)
