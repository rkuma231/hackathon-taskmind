import os
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any

import httpx
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from google.cloud import firestore

# OAuth configuration
OAUTH_CLIENT_ID = os.environ.get("GOOGLE_OAUTH_CLIENT_ID")
OAUTH_CLIENT_SECRET = os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET")
OAUTH_REDIRECT_URI = os.environ.get(
    "GOOGLE_OAUTH_REDIRECT_URI",
    "http://localhost:8080/oauth2callback"
)

# Firestore setup
_db = firestore.Client(project=os.environ.get("GOOGLE_CLOUD_PROJECT"))
_TOKENS = _db.collection("oauth_tokens")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


async def exchange_code_for_tokens(authorization_code: str, user_id: str) -> Dict[str, Any]:
    try:
        response = httpx.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": authorization_code,
                "client_id": OAUTH_CLIENT_ID,
                "client_secret": OAUTH_CLIENT_SECRET,
                "redirect_uri": OAUTH_REDIRECT_URI,
                "grant_type": "authorization_code",
            },
            timeout=30.0,
        )
        response.raise_for_status()
        token_response = response.json()

        _TOKENS.document(user_id).set({
            "access_token": token_response.get("access_token"),
            "refresh_token": token_response.get("refresh_token"),
            "token_type": token_response.get("token_type", "Bearer"),
            "expires_in": token_response.get("expires_in", 3600),
            "expires_at": _utc_now() + timedelta(seconds=token_response.get("expires_in", 3600)),
            "scopes": token_response.get("scope", "").split(),
            "created_at": _utc_now(),
            "user_id": user_id,
        })

        return {
            "success": True,
            "access_token": token_response.get("access_token"),
            "refresh_token": token_response.get("refresh_token"),
            "expires_in": token_response.get("expires_in"),
        }
    
    except Exception as e:
        return {"success": False, "error": str(e)}


async def get_user_credentials(user_id: str) -> Optional[Credentials]:
    try:
        token_doc = _TOKENS.document(user_id).get()

        if not token_doc.exists:
            return None

        token_data = token_doc.to_dict()

        credentials = Credentials(
            token=token_data.get("access_token"),
            refresh_token=token_data.get("refresh_token"),
            token_uri="https://oauth2.googleapis.com/token",
            client_id=OAUTH_CLIENT_ID,
            client_secret=OAUTH_CLIENT_SECRET,
            scopes=token_data.get("scopes", []),
        )
        
        expires_at = token_data.get("expires_at")
        if expires_at and isinstance(expires_at, str):
            expires_at = datetime.fromisoformat(expires_at)
        if expires_at and expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)

        if expires_at and _utc_now() >= expires_at - timedelta(minutes=5):
            request = Request()
            credentials.refresh(request)

            _TOKENS.document(user_id).update({
                "access_token": credentials.token,
                "expires_at": (
                    credentials.expiry.astimezone(timezone.utc)
                    if credentials.expiry
                    else _utc_now() + timedelta(seconds=3600)
                ),
            })

        return credentials

    except Exception as e:
        print(f"Error getting credentials for {user_id}: {str(e)}")
        return None


async def has_valid_tokens(user_id: str) -> bool:
    """Check if user has valid OAuth tokens."""
    credentials = await get_user_credentials(user_id)
    return credentials is not None


async def revoke_tokens(user_id: str) -> bool:
    """Revoke user's OAuth tokens."""
    try:
        _TOKENS.document(user_id).delete()
        return True
    except Exception:
        return False
