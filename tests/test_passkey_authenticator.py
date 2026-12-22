"""The software authenticator in passkey_authenticator.py, checked against the library directly."""

import json

import pytest
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from tests.passkey_authenticator import SoftAuthenticator

RP, ORIGIN = "health.test", "https://health.test"


def _register(auth):
    opts = generate_registration_options(
        rp_id=RP, rp_name="healthsync", user_name="a@b.test", user_id=b"u" * 32,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED,
            user_verification=UserVerificationRequirement.REQUIRED),
    )
    cred = auth.create(json.loads(options_to_json(opts)))
    verified = verify_registration_response(
        credential=cred, expected_challenge=opts.challenge, expected_rp_id=RP, expected_origin=ORIGIN,
        require_user_verification=True)
    return verified


def _sign_in_options():
    opts = generate_authentication_options(rp_id=RP, user_verification=UserVerificationRequirement.REQUIRED)
    return opts, json.loads(options_to_json(opts))


def test_soft_authenticator_registers_and_signs_in():
    auth = SoftAuthenticator()
    reg = _register(auth)
    assert str(reg.fmt) == "none"
    assert reg.credential_id == auth.credential_id
    opts, js = _sign_in_options()
    got = verify_authentication_response(
        credential=auth.get(js), expected_challenge=opts.challenge, expected_rp_id=RP, expected_origin=ORIGIN,
        credential_public_key=reg.credential_public_key, credential_current_sign_count=0,
        require_user_verification=True)
    assert got.new_sign_count == 1
    opts, js = _sign_in_options()
    got = verify_authentication_response(
        credential=auth.get(js), expected_challenge=opts.challenge, expected_rp_id=RP, expected_origin=ORIGIN,
        credential_public_key=reg.credential_public_key, credential_current_sign_count=1,
        require_user_verification=True)
    assert got.new_sign_count == 2


def test_soft_authenticator_wrong_origin_is_refused():
    auth = SoftAuthenticator()
    reg = _register(auth)
    opts, js = _sign_in_options()
    with pytest.raises(WebAuthnException):
        verify_authentication_response(
            credential=auth.get(js, origin="https://other.test"), expected_challenge=opts.challenge,
            expected_rp_id=RP, expected_origin=ORIGIN, credential_public_key=reg.credential_public_key,
            credential_current_sign_count=0, require_user_verification=True)


def test_soft_authenticator_without_user_verification_is_refused():
    auth = SoftAuthenticator()
    reg = _register(auth)
    opts, js = _sign_in_options()
    with pytest.raises(WebAuthnException):
        verify_authentication_response(
            credential=auth.get(js, uv=False), expected_challenge=opts.challenge, expected_rp_id=RP,
            expected_origin=ORIGIN, credential_public_key=reg.credential_public_key,
            credential_current_sign_count=0, require_user_verification=True)


def test_soft_authenticator_sign_count_can_be_set():
    auth = SoftAuthenticator()
    _register(auth)
    _, js = _sign_in_options()
    from webauthn.helpers import base64url_to_bytes, parse_authenticator_data
    data = parse_authenticator_data(base64url_to_bytes(auth.get(js, sign_count=7)["response"]["authenticatorData"]))
    assert data.sign_count == 7
