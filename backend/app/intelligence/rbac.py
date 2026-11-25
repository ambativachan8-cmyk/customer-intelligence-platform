"""Authentication, role-based access control and PII masking.

Two identity modes, selected by CIP_AUTH:
  - "token" (default): `Authorization: Bearer <token>`, tokens configured in CIP_API_TOKENS
    as "token=user_id" pairs separated by commas, compared in constant time.
  - "demo": the `X-User` header picks a synthetic user (for the local console). Refused
    when CIP_ENV=production, so a deployment cannot accidentally run without real auth.
SSO/OIDC would map identity-provider claims onto the same users and roles.
"""
from __future__ import annotations

import hmac
import os
import re
from typing import Any

from fastapi import Header, HTTPException

DEPARTMENTS = ("support", "refunds", "technical_ops", "management")

ROLES: dict[str, dict[str, Any]] = {
    "support_agent": {"departments": {"support"},
                      "permissions": {"case:read", "case:resolve", "kb:read"}},
    "refunds_specialist": {"departments": {"refunds"},
                           "permissions": {"case:read", "case:resolve", "kb:read", "refund:approve", "pii:read"}},
    "tech_ops_engineer": {"departments": {"technical_ops"},
                          "permissions": {"case:read", "case:resolve", "kb:read"}},
    "operations_manager": {"departments": set(DEPARTMENTS),
                           "permissions": {"case:read", "case:resolve", "case:review", "case:reassign", "kb:read", "pii:read",
                                           "refund:approve", "refund:approve_high_value", "dashboard:read",
                                           "audit:read", "data:ingest"}},
}

USERS: dict[str, dict[str, str]] = {
    "asha.support": {"name": "Asha (Support Agent)", "role": "support_agent"},
    "ravi.refunds": {"name": "Ravi (Refunds Specialist)", "role": "refunds_specialist"},
    "neha.techops": {"name": "Neha (Technical Operations)", "role": "tech_ops_engineer"},
    "maya.manager": {"name": "Maya (Operations Manager)", "role": "operations_manager"},
}


class User:
    def __init__(self, user_id: str):
        meta = USERS[user_id]
        self.id, self.name, self.role = user_id, meta["name"], meta["role"]
        self.departments: set[str] = ROLES[self.role]["departments"]
        self.permissions: set[str] = ROLES[self.role]["permissions"]

    def can(self, perm: str) -> bool:
        return perm in self.permissions

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "role": self.role,
                "departments": sorted(self.departments), "permissions": sorted(self.permissions)}


def auth_mode() -> str:
    mode = os.getenv("CIP_AUTH", "token").strip().lower()
    if mode not in ("token", "demo"):
        raise RuntimeError("CIP_AUTH must be 'token' or 'demo'")
    if mode == "demo" and os.getenv("CIP_ENV", "").lower() == "production":
        raise RuntimeError("Refusing demo authentication with CIP_ENV=production")
    return mode


def _tokens() -> dict[str, str]:
    pairs = [p.split("=", 1) for p in os.getenv("CIP_API_TOKENS", "").split(",") if "=" in p]
    return {tok.strip(): uid.strip() for tok, uid in pairs if len(tok.strip()) >= 16 and uid.strip() in USERS}


def current_user(x_user: str | None = Header(default=None),
                 authorization: str | None = Header(default=None)) -> User:
    if auth_mode() == "demo":
        if not x_user or x_user not in USERS:
            raise HTTPException(status_code=401, detail="Unknown or missing demo user")
        return User(x_user)
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    presented = authorization[len("Bearer "):].strip()
    for token, uid in _tokens().items():
        if hmac.compare_digest(token.encode(), presented.encode()):
            return User(uid)
    raise HTTPException(status_code=401, detail="Invalid token")


def require(user: User, perm: str) -> None:
    if not user.can(perm):
        raise HTTPException(status_code=403, detail=f"Role '{user.role}' lacks permission '{perm}'")


_EMAIL = re.compile(r"([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*(@[A-Za-z0-9.-]+)")
_PHONE = re.compile(r"\b(\+?\d[\d -]{7,}\d)\b")


def mask_text(text: str) -> str:
    text = _EMAIL.sub(lambda m: f"{m.group(1)}***{m.group(2)}", text)
    return _PHONE.sub(lambda m: m.group(1)[:3] + "*****" + m.group(1)[-2:], text)


def mask_name(name: str) -> str:
    parts = (name or "").split()
    return " ".join([parts[0]] + [p[0] + "." for p in parts[1:]]) if parts else name
