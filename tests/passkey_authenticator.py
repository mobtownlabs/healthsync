"""A software WebAuthn authenticator for tests. It makes the credential JSON a browser would send
(`PublicKeyCredential.toJSON()`), so server code is checked against the real `webauthn` library.
Made up keys only, one ES256 key pair per instance."""

import hashlib
import json
import os
import struct

import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url

_UP, _UV, _AT = 0x01, 0x04, 0x40
_AAGUID = bytes(16)


class SoftAuthenticator:
    def __init__(self, rp_id: str = "health.test", origin: str = "https://health.test",
                 user_handle: bytes | None = None):
        self.rp_id = rp_id
        self.origin = origin
        self.credential_id = os.urandom(16)
        self.sign_count = 0
        self._key = ec.generate_private_key(ec.SECP256R1())
        # The user handle get() returns, as a discoverable credential does. create() sets it from the
        # options; tests may set it (or None, to send no handle) to act as another credential would.
        self.user_handle: bytes | None = user_handle

    def _client_data(self, kind: str, options: dict, origin: str | None) -> bytes:
        return json.dumps({"type": kind, "challenge": options["challenge"],
                           "origin": origin or self.origin, "crossOrigin": False}).encode()

    def _flags(self, uv: bool, attested: bool = False) -> int:
        return _UP | (_UV if uv else 0) | (_AT if attested else 0)

    def _cose_key(self) -> bytes:
        nums = self._key.public_key().public_numbers()
        return cbor2.dumps({1: 2, 3: -7, -1: 1, -2: nums.x.to_bytes(32, "big"), -3: nums.y.to_bytes(32, "big")})

    def create(self, options: dict, *, origin: str | None = None, rp_id: str | None = None, uv: bool = True) -> dict:
        rp_hash = hashlib.sha256((rp_id or self.rp_id).encode()).digest()
        self.user_handle = base64url_to_bytes(options["user"]["id"]) if "user" in options else None
        cred_data = _AAGUID + struct.pack(">H", len(self.credential_id)) + self.credential_id + self._cose_key()
        auth_data = rp_hash + bytes([self._flags(uv, attested=True)]) + struct.pack(">I", 0) + cred_data
        attestation = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth_data})
        cid = bytes_to_base64url(self.credential_id)
        return {
            "id": cid, "rawId": cid, "type": "public-key", "authenticatorAttachment": "platform",
            "clientExtensionResults": {},
            "response": {
                "clientDataJSON": bytes_to_base64url(self._client_data("webauthn.create", options, origin)),
                "attestationObject": bytes_to_base64url(attestation),
                "transports": ["internal"],
            },
        }

    def get(self, options: dict, *, origin: str | None = None, rp_id: str | None = None,
            sign_count: int | None = None, uv: bool = True) -> dict:
        self.sign_count = self.sign_count + 1 if sign_count is None else sign_count
        rp_hash = hashlib.sha256((rp_id or self.rp_id).encode()).digest()
        auth_data = rp_hash + bytes([self._flags(uv)]) + struct.pack(">I", self.sign_count)
        client_data = self._client_data("webauthn.get", options, origin)
        signature = self._key.sign(auth_data + hashlib.sha256(client_data).digest(), ec.ECDSA(hashes.SHA256()))
        cid = bytes_to_base64url(self.credential_id)
        return {
            "id": cid, "rawId": cid, "type": "public-key", "authenticatorAttachment": "platform",
            "clientExtensionResults": {},
            "response": {
                "clientDataJSON": bytes_to_base64url(client_data),
                "authenticatorData": bytes_to_base64url(auth_data),
                "signature": bytes_to_base64url(signature),
                "userHandle": bytes_to_base64url(self.user_handle) if self.user_handle else None,
            },
        }
