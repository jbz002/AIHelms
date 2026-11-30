"""OpenID Connect 登录测试：PKCE / state / ID Token 验签 / claim 映射 / 回调地址校验。

不依赖网络与 Redis：discovery、JWKS、Redis 均以最小 fake 替换。
"""

import base64
import json
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from jose import jwt

from api.v1.auth import _validate_redirect_uri
from core.config import settings
from exceptions import UnauthorizedError
from services import auth_service, oidc_service

ISSUER = "https://idp.example.com"
CLIENT_ID = "aihelms-test"
REDIRECT_URI = "http://localhost:4002/auth/callback"


def _b64url_uint(value: int) -> str:
    raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _async_return(value):
    async def _inner(*args, **kwargs):
        return value

    return _inner


@pytest.fixture(scope="module")
def rsa_keys():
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


@pytest.fixture(autouse=True)
def oidc_settings(monkeypatch):
    monkeypatch.setattr(settings, "oidc_issuer", ISSUER)
    monkeypatch.setattr(settings, "oidc_client_id", CLIENT_ID)
    monkeypatch.setattr(settings, "oidc_client_secret", "secret")
    monkeypatch.setattr(settings, "oidc_admin_roles", "aihelms-admin,platform-admin")
    monkeypatch.setattr(settings, "oidc_roles_claim", "roles")
    oidc_service.reset_caches()
    yield
    oidc_service.reset_caches()


def _discovery() -> oidc_service.OidcDiscovery:
    return oidc_service.OidcDiscovery(
        issuer=ISSUER,
        authorization_endpoint=f"{ISSUER}/authorize",
        token_endpoint=f"{ISSUER}/token",
        jwks_uri=f"{ISSUER}/jwks",
        userinfo_endpoint=f"{ISSUER}/userinfo",
    )


def _sign_id_token(private_pem: str, nonce: str = "nonce-1", **overrides) -> str:
    claims = {
        "iss": ISSUER,
        "aud": CLIENT_ID,
        "sub": "user-1",
        "nonce": nonce,
        "email": "user@example.com",
        "exp": int(time.time()) + 300,
    }
    claims.update(overrides)
    return jwt.encode(
        claims, private_pem, algorithm="RS256", headers={"kid": "test-kid"}
    )


class _FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        self.store[key] = value


def test_build_code_challenge_matches_rfc7636_vector():
    assert (
        oidc_service.build_code_challenge("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk")
        == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
    )


def test_roles_and_admin_mapping():
    claims = {"roles": ["staff", "aihelms-admin"]}
    assert oidc_service.roles_from_claims(claims) == ["staff", "aihelms-admin"]
    assert oidc_service.is_admin_from_claims(claims) is True


def test_roles_support_single_string_and_admin_miss():
    assert oidc_service.roles_from_claims({"roles": "aihelms-admin"}) == [
        "aihelms-admin"
    ]
    assert oidc_service.is_admin_from_claims({"roles": ["staff"]}) is False
    assert oidc_service.is_admin_from_claims({}) is False


async def test_build_authorize_url_contains_pkce_state_and_nonce(monkeypatch):
    fake_redis = _FakeRedis()
    monkeypatch.setattr(oidc_service, "get_redis", lambda: fake_redis)
    monkeypatch.setattr(oidc_service, "load_discovery", _async_return(_discovery()))

    url = await oidc_service.build_authorize_url(REDIRECT_URI)

    query = parse_qs(urlparse(url).query)
    assert query["response_type"] == ["code"]
    assert query["client_id"] == [CLIENT_ID]
    assert query["redirect_uri"] == [REDIRECT_URI]
    assert query["code_challenge_method"] == ["S256"]

    state = query["state"][0]
    stored = json.loads(fake_redis.store[f"aihelms:oidc:state:{state}"])
    assert stored["redirect_uri"] == REDIRECT_URI
    assert stored["nonce"] == query["nonce"][0]
    assert query["code_challenge"] == [
        oidc_service.build_code_challenge(stored["verifier"])
    ]


async def test_verify_id_token_accepts_valid_token(monkeypatch, rsa_keys):
    jwk_dict, private_pem = rsa_keys
    monkeypatch.setattr(oidc_service, "load_discovery", _async_return(_discovery()))
    monkeypatch.setattr(
        oidc_service.token_verify, "load_jwks", _async_return({"keys": [jwk_dict]})
    )

    claims = await oidc_service.verify_id_token(_sign_id_token(private_pem), "nonce-1")

    assert claims["sub"] == "user-1"


async def test_verify_id_token_rejects_nonce_mismatch(monkeypatch, rsa_keys):
    jwk_dict, private_pem = rsa_keys
    monkeypatch.setattr(oidc_service, "load_discovery", _async_return(_discovery()))
    monkeypatch.setattr(
        oidc_service.token_verify, "load_jwks", _async_return({"keys": [jwk_dict]})
    )

    with pytest.raises(UnauthorizedError):
        await oidc_service.verify_id_token(_sign_id_token(private_pem), "other")


async def test_verify_id_token_rejects_wrong_audience(monkeypatch, rsa_keys):
    jwk_dict, private_pem = rsa_keys
    monkeypatch.setattr(oidc_service, "load_discovery", _async_return(_discovery()))
    monkeypatch.setattr(
        oidc_service.token_verify, "load_jwks", _async_return({"keys": [jwk_dict]})
    )

    with pytest.raises(UnauthorizedError):
        await oidc_service.verify_id_token(
            _sign_id_token(private_pem, aud="another-client"), "nonce-1"
        )


async def test_verify_id_token_rejects_expired(monkeypatch, rsa_keys):
    jwk_dict, private_pem = rsa_keys
    monkeypatch.setattr(oidc_service, "load_discovery", _async_return(_discovery()))
    monkeypatch.setattr(
        oidc_service.token_verify, "load_jwks", _async_return({"keys": [jwk_dict]})
    )

    with pytest.raises(UnauthorizedError):
        await oidc_service.verify_id_token(
            _sign_id_token(private_pem, exp=int(time.time()) - 10), "nonce-1"
        )


async def test_login_with_code_maps_admin_and_external_identity(monkeypatch):
    fake_user = SimpleNamespace(id=7, is_active=True)
    captured: dict = {}

    monkeypatch.setattr(
        oidc_service,
        "_consume_state",
        _async_return(
            {"verifier": "v", "nonce": "nonce-1", "redirect_uri": REDIRECT_URI}
        ),
    )
    monkeypatch.setattr(
        oidc_service,
        "_exchange_code",
        _async_return({"id_token": "token", "access_token": "access"}),
    )
    monkeypatch.setattr(
        oidc_service,
        "verify_id_token",
        _async_return(
            {
                "sub": "user-1",
                "email": "user@example.com",
                "roles": ["staff", "aihelms-admin"],
            }
        ),
    )
    monkeypatch.setattr(
        oidc_service.external_identity_service,
        "resolve_user",
        _async_return((fake_user, False)),
    )

    async def fake_issue(session, user, *, is_admin, extra_claims):
        captured["is_admin"] = is_admin
        captured["extra_claims"] = extra_claims
        return "local-jwt"

    monkeypatch.setattr(auth_service, "issue_login_token", fake_issue)

    token, user = await oidc_service.login_with_code(None, "code", "state")

    assert token == "local-jwt"
    assert user is fake_user
    assert captured["is_admin"] is True
    assert captured["extra_claims"]["external_id"] == "user-1"
    assert captured["extra_claims"]["auth_provider"] == "oidc"


async def test_login_with_code_rejects_disabled_user(monkeypatch):
    monkeypatch.setattr(
        oidc_service,
        "_consume_state",
        _async_return(
            {"verifier": "v", "nonce": "nonce-1", "redirect_uri": REDIRECT_URI}
        ),
    )
    monkeypatch.setattr(
        oidc_service, "_exchange_code", _async_return({"id_token": "token"})
    )
    monkeypatch.setattr(
        oidc_service, "verify_id_token", _async_return({"sub": "user-1"})
    )
    monkeypatch.setattr(
        oidc_service.external_identity_service,
        "resolve_user",
        _async_return((SimpleNamespace(id=8, is_active=False), False)),
    )

    with pytest.raises(UnauthorizedError):
        await oidc_service.login_with_code(None, "code", "state")


async def test_login_with_code_rejects_unknown_state(monkeypatch):
    async def missing_state(state):
        raise UnauthorizedError("登录状态已失效，请重新登录")

    monkeypatch.setattr(oidc_service, "_consume_state", missing_state)

    with pytest.raises(UnauthorizedError):
        await oidc_service.login_with_code(None, "code", "state")


def test_redirect_uri_accepts_site_and_admin_callback():
    _validate_redirect_uri("http://localhost:4002/auth/callback")
    _validate_redirect_uri("https://ai.example.com/auth/callback")
    _validate_redirect_uri("https://ai.example.com/admin/auth/callback")


@pytest.mark.parametrize(
    "bad_uri",
    [
        "http://evil.example.com/steal",
        "javascript:alert(1)",
        "https://ai.example.com/auth/callback?next=evil",
        "https://ai.example.com/auth/callback#fragment",
        "/auth/callback",
    ],
)
def test_redirect_uri_rejects_non_callback(bad_uri):
    with pytest.raises(HTTPException):
        _validate_redirect_uri(bad_uri)


def test_list_login_providers_reflects_configuration():
    providers = auth_service.list_login_providers()
    assert providers["oidc"]["enabled"] is True
    assert providers["oidc"]["display_name"]
