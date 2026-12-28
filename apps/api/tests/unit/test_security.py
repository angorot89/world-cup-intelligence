import uuid

import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.errors import AuthenticationError
from app.core.security import (
    PasswordService,
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_refresh_token,
    normalize_email,
)
from app.models.auth import User


def test_password_hash_and_verify() -> None:
    service = PasswordService()
    encoded = service.hash("a sufficiently long password")
    assert encoded != "a sufficiently long password"
    assert service.verify("a sufficiently long password", encoded)
    assert not service.verify("incorrect", encoded)


def test_access_token_round_trip(settings: Settings) -> None:
    user = User(
        id=uuid.uuid4(),
        email="person@example.test",
        email_normalized="person@example.test",
        password_hash="unused",
        auth_version=7,
    )
    token = create_access_token(user, settings)
    claims = decode_access_token(token, settings)
    assert claims.user_id == user.id
    assert claims.auth_version == 7


def test_access_token_rejects_wrong_secret(settings: Settings) -> None:
    user = User(
        id=uuid.uuid4(),
        email="person@example.test",
        email_normalized="person@example.test",
        password_hash="unused",
        auth_version=1,
    )
    token = create_access_token(user, settings)
    other_settings = settings.model_copy(
        update={"jwt_secret": SecretStr("different-secret-that-is-long-enough-for-this-test")}
    )
    with pytest.raises(AuthenticationError):
        decode_access_token(token, other_settings)


def test_refresh_tokens_are_stored_as_hashes(settings: Settings) -> None:
    material = generate_refresh_token(settings)
    assert material.raw_token != material.token_hash
    assert hash_refresh_token(material.raw_token) == material.token_hash


def test_email_normalization() -> None:
    assert normalize_email("  Person@Example.TEST ") == "person@example.test"
