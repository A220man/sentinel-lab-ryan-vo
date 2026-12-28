import time
from typing import Optional, Dict, Any

import httpx
from jose import jwt, jwk, JWTError
from fastapi import Request, HTTPException, Depends
from fastapi.security import OAuth2AuthorizationCodeBearer
from pydantic import BaseModel

from app.core.config import settings


class KeycloakUser(BaseModel):
    sub: str  # Keycloak user ID
    email: Optional[str] = None
    preferred_username: Optional[str] = None
    name: Optional[str] = None


# OAuth2 scheme configured for Keycloak
# Token URL and authorization URL are set from deployment settings via env vars
oauth2_scheme = OAuth2AuthorizationCodeBearer(
    tokenUrl=settings.oidc_redirect_uri or "/token",
    authorizationUrl=settings.oidc_issuer_url + "/protocol/openid-connect/auth" if settings.oidc_issuer_url else "/auth/keycloak/authorize",
    scopes={"openid": "OpenID", "profile": "User Profile"},
)


# Cache of realm signing keys keyed by issuer URL.
_jwks_cache: Dict[str, Dict[str, Any]] = {}


def fetch_jwks(issuer: str) -> Dict[str, Any]:
    """Fetch (and cache) the OpenID Connect signing keys for a realm.

    Kept as a module-level function so tests can substitute a fixture.
    """
    cached = _jwks_cache.get(issuer)
    if cached is not None:
        return cached
    url = f"{issuer.rstrip('/')}/protocol/openid-connect/certs"
    resp = httpx.get(url, timeout=5.0)
    resp.raise_for_status()
    jwks = resp.json()
    _jwks_cache[issuer] = jwks
    return jwks


def _unverified_payload(token: str) -> Dict[str, Any]:
    """Development-only decode without signature verification.

    Only used when no OIDC issuer is configured, so local development keeps
    working without a running Keycloak instance.
    """
    return jwt.decode(token, "", options={"verify_signature": False}, algorithms=["RS256"])


def verify_token(token: str) -> Dict[str, Any]:
    """Verify a Keycloak JWT and return its claims.

    When an issuer is configured the token signature is verified against the
    realm JWKS and the standard `exp`, `iss` and `aud` claims are validated.
    Without a configured issuer the token is decoded unverified for local dev.
    """
    issuer = settings.oidc_issuer_url
    if not issuer:
        return _unverified_payload(token)

    try:
        jwks = fetch_jwks(issuer)
    except Exception as e:  # network/HTTP/parse failure
        raise HTTPException(
            status_code=401,
            detail=f"Unable to fetch signing keys: {e}",
        )

    try:
        # Resolve the key by matching the token header `kid` against the JWKS.
        header = jwt.get_unverified_header(token)
        kid = header.get("kid")
        key_data = None
        for k in jwks.get("keys", []):
            if k.get("kid") == kid:
                key_data = k
                break
        if key_data is None:
            raise HTTPException(
                status_code=401,
                detail="Signing key not found for token",
            )
        key = jwk.construct(key_data, algorithm="RS256")
        payload = jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            audience=settings.oidc_client_id,
            issuer=issuer,
            options={"verify_aud": settings.oidc_client_id is not None},
        )
        return payload
    except HTTPException:
        raise
    except JWTError as e:
        raise HTTPException(
            status_code=401,
            detail=f"Invalid authentication credentials: {e}",
        )


def _to_user(payload: Dict[str, Any]) -> KeycloakUser:
    return KeycloakUser(
        sub=str(payload["sub"]),
        email=payload.get("email"),
        preferred_username=payload.get("preferred_username"),
        name=payload.get("name"),
    )


def get_current_user(
    token: str = Depends(oauth2_scheme),
) -> KeycloakUser:
    """Validate Keycloak JWT and return user payload."""
    return _to_user(verify_token(token))


# Standalone version for use outside Depends (e.g., in route handlers manually)
def get_current_user_from_token(token: str) -> KeycloakUser:
    """Decode/verify a Keycloak JWT token without the Depends wrapper.

    Used by route handlers that extract the token themselves
    (e.g., from Authorization header or cookies).
    """
    return _to_user(verify_token(token))


def get_current_user_optional(
    token: str = Depends(oauth2_scheme),
) -> Optional[KeycloakUser]:
    """Optional auth: returns user if token present, else None.

    Used for routes that work both with and without authentication.
    """
    try:
        return get_current_user(token=token)
    except HTTPException:
        return None
