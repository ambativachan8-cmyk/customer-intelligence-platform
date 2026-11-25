"""Operations API (/api/v1): role-scoped cases, human actions, grounded KB, dashboard, audit."""
from __future__ import annotations

from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import pipeline, retrieval, store, synthetic
from .rbac import User, current_user, require

router = APIRouter(prefix="/api/v1", tags=["customer-intelligence"])
CONSOLE = Path(__file__).resolve().parent.parent / "static" / "console.html"


class Turn(BaseModel):
    speaker: Literal["customer", "agent"]
    text: str = Field(min_length=1, max_length=4000)


class ConversationIn(BaseModel):
    conversation_id: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    customer_id: str
    order_id: Optional[str] = None
    channel: Literal["chat", "email", "call"] = "chat"
    created_at: Optional[str] = None
    turns: list[Turn] = Field(min_length=1, max_length=100)


class ActionIn(BaseModel):
    action: Literal["approve", "reject", "resolve", "reassign"]
    note: str = Field(default="", max_length=1000)
    department: Optional[str] = None


def load_synthetic() -> int:
    store.init(reset=True)
    convs = synthetic.conversations()
    for conv in convs:
        pipeline.process_conversation(conv)
    return len(convs)


@router.get("/me")
def me(user: User = Depends(current_user)) -> dict:
    return user.public()


@router.post("/conversations")
def ingest(conv: ConversationIn, user: User = Depends(current_user)) -> dict:
    require(user, "data:ingest")
    case = pipeline.process_conversation(conv.model_dump(exclude_none=True) | {"turns": [t.model_dump() for t in conv.turns]})
    return pipeline.present(case, user)


@router.get("/cases")
def cases(status: Optional[str] = None, department: Optional[str] = None,
          user: User = Depends(current_user)) -> list[dict]:
    require(user, "case:read")
    scope = user.departments if not department else (user.departments & {department})
    rows = store.list_cases(scope, status) if scope else []
    if "management" in user.departments and not department:
        seen = {r["case_id"] for r in rows}
        rows += [c for c in store.all_cases() if c["management_attention"] and c["case_id"] not in seen]
    return [pipeline.present(c, user) for c in rows]


@router.get("/cases/{case_id}")
def case_detail(case_id: str, user: User = Depends(current_user)) -> dict:
    require(user, "case:read")
    case = store.get_case(case_id)
    if not case or not pipeline.visible(case, user):
        raise HTTPException(status_code=404, detail="Case not found")
    return pipeline.present(case, user, detail=True)


@router.post("/cases/{case_id}/actions")
def case_action(case_id: str, body: ActionIn, user: User = Depends(current_user)) -> dict:
    return pipeline.present(pipeline.act(case_id, user, body.action, body.note, body.department), user, detail=True)


@router.get("/kb/answer")
def kb_answer(q: str, user: User = Depends(current_user)) -> dict:
    require(user, "kb:read")
    return retrieval.answer(q)


@router.get("/dashboard")
def dashboard(user: User = Depends(current_user)) -> dict:
    require(user, "dashboard:read")
    return pipeline.metrics()


@router.get("/audit")
def audit(limit: int = 200, user: User = Depends(current_user)) -> list[dict]:
    require(user, "audit:read")
    return store.events(limit=limit)


@router.post("/demo/reset")
def demo_reset(user: User = Depends(current_user)) -> dict:
    require(user, "data:ingest")
    return {"status": "reloaded", "conversations": load_synthetic()}


console_router = APIRouter()


@console_router.get("/console", include_in_schema=False)
def console() -> FileResponse:
    return FileResponse(CONSOLE)
