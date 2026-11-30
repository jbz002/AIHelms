"""集成信任方（形态 A：不走 AI Hub 的外部平台）测试。

覆盖：本地 JWKS 验签、用户维度约束、令牌 TTL 上限、iss/aud/签名校验、
用户映射（新建/复用/email 合并）、API 层信任方与 AI Hub 双通道路由。
"""

import base64
import time
import uuid

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jose import jwt
from sqlalchemy import delete
from starlette.requests import Request

from core import token_verify
from core.config import settings
from core.database import get_worker_session_factory
from exceptions import UnauthorizedError
from models.db import UserExternalIdentity
from services import trust_identity_service

ISSUER = "https://partner.example.com"
AUD = "aihelms"
JWKS_URL = "https://partner.example.com/.well-known/jwks.json"
PROVIDER = "partner-test"


def _b64url_uint(value: int) -> str:
    raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _gen_keys():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    numbers = private_key.public_key().public_numbers()
    jwk_dict = {
        "kty": "RSA",
        "kid": "test-kid",
        "use": "sig",
        "alg": "RS256",
        "n": _b64url_uint(numbers.n),
        "e": _b64url_uint(numbers.e),
    }
    private_pem = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    return jwk_dict, private_pem


@pytest.fixture(scope="module")
def rsa_keys():
    return _gen_keys()


@pytest.fixture(autouse=True)
def trust_settings(monkeypatch):
    monkeypatch.setattr(settings, "integration_trust_provider", PROVIDER)
    monkeypatch.setattr(settings, "integration_trust_issuer", ISSUER)
    monkeypatch.setattr(settings, "integration_trust_audience", AUD)
    monkeypatch.setattr(settings, "integration_trust_jwks_url", JWKS_URL)
    monkeypatch.setattr(settings, "integration_trust_max_ttl_seconds", 300)
    token_verify.reset_caches()
    yield
    token_verify.reset_caches()


@pytest.fixture
def mock_jwks(monkeypatch, rsa_keys):
    jwk_dict, _ = rsa_keys

    async def _load(url, timeout=None):
        return {"keys": [jwk_dict]}

    monkeypatch.setattr(token_verify, "load_jwks", _load)


def _token(
    private_pem: str, *, sub: str = "partner-user-1", ttl: int = 120, **over
) -> str:
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": AUD,
        "sub": sub,
        "iat": now,
        "exp": now + ttl,
        "email": f"{sub}@example.com",
    }
    claims.update(over)
    return jwt.encode(
        claims, private_pem, algorithm="RS256", headers={"kid": "test-kid"}
    )


def _make_request(authorization: str) -> Request:
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/integration/identity",
        "raw_path": b"/api/v1/integration/identity",
        "query_string": b"",
        "headers": [(b"authorization", authorization.encode())],
        "client": ("127.0.0.1", 12345),
    }
    return Request(scope)


def _session():
    return get_worker_session_factory()()


# --- 验签与令牌约束 ---


async def test_verify_token_accepts_valid_partner_token(mock_jwks, rsa_keys):
    _, private_pem = rsa_keys
    claims = await trust_identity_service.verify_token(_token(private_pem))
    assert claims["sub"] == "partner-user-1"


async def test_verify_token_rejects_missing_subject(mock_jwks, rsa_keys):
    _, private_pem = rsa_keys
    with pytest.raises(UnauthorizedError):
        await trust_identity_service.verify_token(_token(private_pem, sub=""))


async def test_verify_token_rejects_missing_expiry(mock_jwks, rsa_keys):
    _, private_pem = rsa_keys
    token = jwt.encode(
        {"iss": ISSUER, "aud": AUD, "sub": "u-1"},
        private_pem,
        algorithm="RS256",
        headers={"kid": "test-kid"},
    )
    with pytest.raises(UnauthorizedError):
        await trust_identity_service.verify_token(token)


async def test_verify_token_rejects_long_ttl(mock_jwks, rsa_keys):
    _, private_pem = rsa_keys
    with pytest.raises(UnauthorizedError):
        await trust_identity_service.verify_token(_token(private_pem, ttl=600))


async def test_verify_token_rejects_wrong_issuer(mock_jwks, rsa_keys):
    _, private_pem = rsa_keys
    with pytest.raises(UnauthorizedError):
        await trust_identity_service.verify_token(
            _token(private_pem, iss="https://evil.example.com")
        )


async def test_verify_token_rejects_wrong_audience(mock_jwks, rsa_keys):
    _, private_pem = rsa_keys
    with pytest.raises(UnauthorizedError):
        await trust_identity_service.verify_token(_token(private_pem, aud="other"))


async def test_verify_token_rejects_bad_signature(mock_jwks, rsa_keys):
    _, private_pem = rsa_keys
    forged_jwk, forged_pem = _gen_keys()
    with pytest.raises(UnauthorizedError):
        await trust_identity_service.verify_token(_token(forged_pem))


# --- 用户映射（真实 DB） ---


@pytest.fixture
async def cleanup_identities():
    yield
    async with _session() as session:
        await session.execute(
            delete(UserExternalIdentity).where(
                UserExternalIdentity.provider == PROVIDER
            )
        )
        await session.commit()


async def test_resolve_user_creates_and_provisions(cleanup_identities, monkeypatch):
    from unittest.mock import AsyncMock

    provision = AsyncMock()
    monkeypatch.setattr(
        "services.trust_identity_service.user_service.provision_user_resources",
        provision,
    )
    external_id = f"p-{uuid.uuid4().hex[:8]}"
    async with _session() as session:
        user = await trust_identity_service.resolve_user(
            session, {"sub": external_id, "email": f"{external_id}@example.com"}
        )
        await session.commit()
        assert user.id is not None
        assert provision.await_count == 1

        again = await trust_identity_service.resolve_user(
            session, {"sub": external_id, "email": f"{external_id}@example.com"}
        )
        assert again.id == user.id
        assert provision.await_count == 1


async def test_resolve_user_reuses_existing_email(cleanup_identities, monkeypatch):
    from unittest.mock import AsyncMock

    monkeypatch.setattr(
        "services.trust_identity_service.user_service.provision_user_resources",
        AsyncMock(),
    )
    email = f"shared-{uuid.uuid4().hex[:8]}@example.com"
    async with _session() as session:
        first = await trust_identity_service.resolve_user(
            session, {"sub": f"a-{uuid.uuid4().hex[:8]}", "email": email}
        )
        await session.commit()
        second = await trust_identity_service.resolve_user(
            session, {"sub": f"b-{uuid.uuid4().hex[:8]}", "email": email}
        )
        await session.commit()
        assert second.id == first.id


# --- API 层双通道路由 ---


async def test_api_routes_partner_token_to_trust_channel(mock_jwks, rsa_keys):
    from api.v1.integration import verify_integration_caller

    _, private_pem = rsa_keys
    caller = await verify_integration_caller(
        _make_request(f"Bearer {_token(private_pem)}")
    )
    assert caller["caller_type"] == "user"
    assert caller["provider"] == PROVIDER
    assert caller["user_id"] == "partner-user-1"


async def test_api_partner_token_failure_does_not_fallback(monkeypatch):
    """iss 命中信任方但验签失败时必须直接拒，不能回落到 AI Hub。"""
    from api.v1 import integration as integration_api

    async def _boom(token):
        raise UnauthorizedError("身份令牌校验失败")

    async def _should_not_call(request):
        raise AssertionError("must not fall back to AI Hub")

    monkeypatch.setattr(integration_api.trust_identity_service, "verify_token", _boom)
    monkeypatch.setattr(integration_api, "verify_aihub_credential", _should_not_call)

    token = jwt.encode(
        {"iss": ISSUER, "aud": AUD, "sub": "u-1"},
        "not-a-real-key",
        algorithm="HS256",
    )
    with pytest.raises(UnauthorizedError):
        await integration_api.verify_integration_caller(
            _make_request(f"Bearer {token}")
        )


async def test_api_opaque_token_falls_back_to_aihub(monkeypatch):
    from api.v1 import integration as integration_api

    async def _aihub(request):
        return {"valid": True, "caller_type": "user", "user_id": "aihub-u1"}

    monkeypatch.setattr(integration_api, "verify_aihub_credential", _aihub)
    caller = await integration_api.verify_integration_caller(
        _make_request("Bearer opaque-aihub-token")
    )
    assert caller["provider"] == "aihub"
    assert caller["user_id"] == "aihub-u1"
