"""Anonymous owner token: lets a visitor see only the contacts they scanned.

Stand-in for user accounts in this prototype (accounts are part of the full
Avtive app). The token is a random UUID in an HttpOnly cookie.
"""
from __future__ import annotations

import re
import uuid

from flask import Response, current_app, g, request

COOKIE = "avtive_owner"
_UUID = re.compile(r"^[0-9a-f-]{36}$")


def owner_token() -> str:
    if "owner_token" not in g:
        token = request.cookies.get(COOKIE, "")
        g.owner_token_new = not _UUID.match(token)
        g.owner_token = str(uuid.uuid4()) if g.owner_token_new else token
    return g.owner_token


def persist_owner_token(response: Response) -> Response:
    if g.get("owner_token_new"):
        response.set_cookie(
            COOKIE, g.owner_token, max_age=60 * 60 * 24 * 365, httponly=True, samesite="Lax",
            secure=current_app.config.get("SESSION_COOKIE_SECURE", False),
        )
    return response
