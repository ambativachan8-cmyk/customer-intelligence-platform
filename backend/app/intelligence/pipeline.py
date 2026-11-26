"""Case pipeline: conversation -> signals -> grounded retrieval -> routing -> policy -> case.

Also owns human-in-the-loop actions (approve / reject / resolve / reassign), approval
authority, and operational metrics. Each pipeline stage is timed and stored as a trace span.
"""
from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone
from statistics import mean
from typing import Any, Callable, Optional

from fastapi import HTTPException

from .. import config, database, policy
from . import retrieval, signals, store
from .rbac import DEPARTMENTS, User, mask_name, mask_text

SLA_HOURS = {"P1": 4, "P2": 24, "P3": 72}
REFUND_THEMES = {"refund_return", "product_quality", "delivery_logistics"}
OPEN_STATES = {"open", "pending_approval", "pending_review"}

KB_QUERY = {
    "refund_return": "refund return window eligibility",
    "product_quality": "damaged defective product photo proof",
    "delivery_logistics": "missing package delayed delivery courier",
    "payment_billing": "double charged payment refund timeline",
    "account_technical": "login otp app crash checkout error",
    "feedback_feature": "tone communication acknowledge next step summary",
    "general_inquiry": "escalate operations manager premium customer churning"
}


def customer_text(conv: dict[str, Any]) -> str:
    return " ".join(t["text"] for t in conv["turns"] if t.get("speaker") == "customer")


def route(sig: dict[str, Any], order: Optional[dict[str, Any]], customer: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Pick the owning department, priority and whether management must see it."""
    theme = sig["primary_theme"]
    reasons = [f"primary theme: {theme}"]
    if theme == "account_technical":
        dept = "technical_ops"
    elif theme == "payment_billing" or (theme in REFUND_THEMES and order):
        dept = "refunds"
    else:
        dept = "support"
    high_value = bool(order and order.get("price", 0) > config.HIGH_VALUE_THRESHOLD)
    flagged = bool(customer and customer.get("risk_flag")) and dept == "refunds"
    premium_churn = bool(customer and customer.get("tier") == "premium" and sig["churn_risk"]["level"] != "low")
    mgmt = sig["escalation_risk"]["level"] == "high" or premium_churn or high_value or flagged
    if sig["escalation_risk"]["level"] == "high":
        reasons.append("high escalation risk: " + ", ".join(sig["escalation_risk"]["evidence"]))
    if premium_churn:
        reasons.append("premium customer at churn risk")
    if high_value:
        reasons.append(f"order value above {config.HIGH_VALUE_THRESHOLD}")
    if flagged:
        reasons.append("customer flagged for refund abuse")
    if mgmt or sig["churn_risk"]["level"] == "high":
        priority = "P1"
    elif sig["escalation_risk"]["level"] == "medium" or sig["sentiment"] < -0.15:
        priority = "P2"
    else:
        priority = "P3"
    return {"department": dept, "priority": priority, "sla_hours": SLA_HOURS[priority],
            "management_attention": mgmt, "reasons": reasons}


def _timed(spans: list[dict[str, Any]], stage: str, fn: Callable[[], Any]) -> Any:
    start = time.perf_counter()
    try:
        out = fn()
        spans.append({"stage": stage, "duration_ms": round((time.perf_counter() - start) * 1000, 3), "status": "ok"})
        return out
    except Exception as exc:  # recorded, then re-raised
        spans.append({"stage": stage, "duration_ms": round((time.perf_counter() - start) * 1000, 3),
                      "status": "error", "detail": str(exc)[:200]})
        raise


def process_conversation(conv: dict[str, Any]) -> dict[str, Any]:
    spans: list[dict[str, Any]] = []
    customer = database.get_customer(conv["customer_id"])
    if not customer:
        raise HTTPException(status_code=404, detail=f"Customer {conv['customer_id']} not found")
    if store.get_conversation(conv["conversation_id"]):
        raise HTTPException(status_code=409, detail="Conversation already ingested")
    order = database.get_order(conv["order_id"]) if conv.get("order_id") else None
    conv.setdefault("created_at", store.now_iso())
    _timed(spans, "ingest", lambda: store.save_conversation(conv))
    text = customer_text(conv)
    sig = _timed(spans, "signals", lambda: signals.analyze(text, customer.get("tier")))
    kb = _timed(spans, "retrieval", lambda: retrieval.search(KB_QUERY[sig["primary_theme"]] + " " + text, k=2))
    routing = _timed(spans, "routing", lambda: route(sig, order, customer))

    decision, checks, status, required = None, [], "open", None
    if routing["department"] == "refunds" and order and sig["primary_theme"] in REFUND_THEMES:
        decision, checks = _timed(spans, "policy", lambda: policy.decide_refund(customer, order, text))
        if decision == "escalated":
            status = "pending_approval"
            big = order.get("price", 0) > config.HIGH_VALUE_THRESHOLD or customer.get("risk_flag")
            required = "refund:approve_high_value" if big else "refund:approve"
        else:
            status = "resolved_by_policy"
    if status == "open" and routing["management_attention"]:
        status = "pending_review"

    case_id = f"CASE-{uuid.uuid5(uuid.NAMESPACE_URL, conv['conversation_id']).hex[:8].upper()}"
    case = {
        "case_id": case_id, "conversation_id": conv["conversation_id"], "customer_id": conv["customer_id"],
        "order_id": conv.get("order_id"), "department": routing["department"], "priority": routing["priority"],
        "sla_hours": routing["sla_hours"], "status": status, "decision": decision, "required_permission": required,
        "management_attention": int(routing["management_attention"]),
        "summary": f"{sig['primary_theme'].replace('_', ' ')} via {conv['channel']}"
                   + (f" on {order['product_name']}" if order else ""),
        "signals": sig, "policy_checks": checks, "kb_citations": [h["citation"] for h in kb], "routing": routing,
        "created_at": conv["created_at"], "updated_at": store.now_iso(),
    }
    _timed(spans, "persist", lambda: store.save_case(case))
    store.add_event(case_id, "system", "pipeline", "created", None, status,
                    f"routed to {routing['department']} ({routing['priority']}); decision={decision}")
    store.add_traces(case_id, uuid.uuid4().hex[:12], spans)
    return store.get_case(case_id)


# ------------------------------------------------------------------ access & actions
def visible(case: dict[str, Any], user: User) -> bool:
    return case["department"] in user.departments or (case["management_attention"] and "management" in user.departments)


def present(case: dict[str, Any], user: User, detail: bool = False) -> dict[str, Any]:
    """Shape a case for a user, masking PII for roles without pii:read."""
    out = dict(case)
    customer = database.get_customer(case["customer_id"]) or {}
    show_pii = user.can("pii:read")
    out["customer"] = {"customer_id": customer.get("customer_id"), "tier": customer.get("tier"),
                       "name": customer.get("name") if show_pii else mask_name(customer.get("name", "")),
                       "email": customer.get("email") if show_pii else mask_text(customer.get("email", ""))}
    out["pii_masked"] = not show_pii
    if detail:
        conv = store.get_conversation(case["conversation_id"]) or {"turns": []}
        out["conversation"] = [{"speaker": t["speaker"], "text": t["text"] if show_pii else mask_text(t["text"])}
                               for t in conv["turns"]]
        out["order"] = database.get_order(case["order_id"]) if case.get("order_id") else None
        out["events"] = store.events(case["case_id"])
        out["trace"] = store.traces(case["case_id"])
        out["kb_answer"] = retrieval.answer(KB_QUERY[case["signals"]["primary_theme"]])
    return out


def act(case_id: str, user: User, action: str, note: str = "", department: Optional[str] = None) -> dict[str, Any]:
    case = store.get_case(case_id)
    if not case or not visible(case, user):
        raise HTTPException(status_code=404, detail="Case not found")
    if not note.strip():
        raise HTTPException(status_code=422, detail="A note is required for every human action")
    before = case["status"]
    if action in ("approve", "reject"):
        if before != "pending_approval":
            raise HTTPException(status_code=409, detail=f"Case is {before}, not pending approval")
        if not user.can(case["required_permission"]):
            raise HTTPException(status_code=403,
                                detail=f"Approval needs '{case['required_permission']}' (role {user.role})")
        case["status"] = "approved_by_human" if action == "approve" else "rejected_by_human"
    elif action == "resolve":
        if not user.can("case:resolve") or before not in OPEN_STATES or before == "pending_approval":
            raise HTTPException(status_code=409, detail=f"Cannot resolve a case that is {before}")
        if before == "pending_review" and not user.can("case:review"):
            raise HTTPException(status_code=403, detail="Management review: only a manager can resolve this case")
        case["status"] = "resolved"
    elif action == "reassign":
        if not user.can("case:reassign"):
            raise HTTPException(status_code=403, detail="Role lacks permission 'case:reassign'")
        if department not in DEPARTMENTS:
            raise HTTPException(status_code=422, detail="Unknown department")
        case["department"] = department
    else:
        raise HTTPException(status_code=422, detail="Unknown action")
    case["updated_at"] = store.now_iso()
    store.save_case(case)
    store.add_event(case_id, user.id, user.role, action, before, case["status"], note.strip())
    return store.get_case(case_id)


# ------------------------------------------------------------------ metrics
def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    v = sorted(values)
    return round(v[min(len(v) - 1, int(0.95 * len(v)))], 3)


def metrics(now: Optional[datetime] = None) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    cases = store.all_cases()

    def count(key: str) -> dict[str, int]:
        out: dict[str, int] = {}
        for c in cases:
            out[str(c[key])] = out.get(str(c[key]), 0) + 1
        return out

    breaches = [c["case_id"] for c in cases if c["status"] in OPEN_STATES
                and (now - datetime.fromisoformat(c["created_at"])).total_seconds() / 3600 > c["sla_hours"]]
    spans = store.traces()
    stages: dict[str, list[float]] = {}
    for s in spans:
        stages.setdefault(s["stage"], []).append(s["duration_ms"])
    return {
        "cases": len(cases),
        "by_department": count("department"), "by_status": count("status"), "by_priority": count("priority"),
        "by_decision": {k: v for k, v in count("decision").items() if k != "None"},
        "awaiting_human": sum(1 for c in cases if c["status"] in ("pending_approval", "pending_review")),
        "management_attention": sum(1 for c in cases if c["management_attention"]),
        "avg_sentiment": round(mean([c["signals"]["sentiment"] for c in cases]), 3) if cases else 0.0,
        "high_churn_risk": sum(1 for c in cases if c["signals"]["churn_risk"]["level"] == "high"),
        "feature_requests": sum(1 for c in cases if c["signals"]["feature_request"]["detected"]),
        "sla_breaches": len(breaches), "sla_breach_cases": breaches,
        "pipeline_latency_ms": {k: {"avg": round(mean(v), 3), "p95": _p95(v), "n": len(v)} for k, v in stages.items()},
        "pipeline_errors": sum(1 for s in spans if s["status"] != "ok"),
    }
