from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import RedirectResponse
from typing import Optional

from app.core.config import settings
from app.core.database import Base, engine
from app.core.auth import oauth2_scheme, get_current_user, get_current_user_from_token, KeycloakUser
from app.api.routes import router as api_router
from app.models import Course, Module, Lesson, Roadmap, RoadmapStep

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="LLM Course Platform with Roadmaps and Colab Notebooks",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

Base.metadata.create_all(bind=engine)

app.include_router(api_router)


@app.get("/")
async def root():
    return {
        "name": settings.app_name,
        "version": settings.app_version,
        "description": "LLM Course Platform with Roadmaps and Colab Notebooks",
    }


@app.get("/auth/status")
async def auth_status():
    """OIDC auth status endpoint."""
    return {
        "oidc_enabled": settings.oidc_enabled,
        "issuer_url": settings.oidc_issuer_url,
        "client_id": settings.oidc_client_id,
        "configured": settings.oidc_enabled and settings.oidc_issuer_url is not None,
    }


@app.get("/auth/login")
async def auth_login():
    """Initiate Keycloak OIDC login.

    Returns the Keycloak authorization URL for the frontend to redirect the user.
    """
    issuer = settings.oidc_issuer_url or "http://localhost:8080/realms/sentinel-lab"
    auth_url = f"{issuer}/protocol/openid-connect/auth?response_type=code&client_id={settings.oidc_client_id or 'sentinel-lab'}&redirect_uri={settings.oidc_redirect_uri or 'http://localhost:5173/callback'}&scope=openid%20profile"
    return {"authorization_url": auth_url}


@app.get("/auth/logout")
async def auth_logout():
    """Initiate Keycloak OIDC logout.

    Redirects to Keycloak end_session_endpoint.
    """
    issuer = settings.oidc_issuer_url or "http://localhost:8080/realms/sentinel-lab"
    logout_url = f"{issuer}/protocol/openid-connect/logout?redirect_uri={settings.oidc_redirect_uri or 'http://localhost:5173/'}"
    return {"logout_url": logout_url}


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
