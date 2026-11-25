"""Customer Intelligence Platform: signals, retrieval, routing, policy, RBAC, HITL, observability."""
import json
import os
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import database
from app.intelligence import pipeline, retrieval, signals, store, synthetic
from app.intelligence.api import load_synthetic
from app.main import app

os.environ["CIP_AUTH"] = "demo"  # these tests exercise RBAC through the demo identity mode

H = {u: {"X-User": u} for u in ("maya.manager", "ravi.refunds", "asha.support", "neha.techops")}


@pytest.fixture()
def client():
    database.init_db(reset=True)
    load_synthetic()
    with TestClient(app) as c:
        yield c


def case_for(conv_id: str) -> dict:
    return next(c for c in store.all_cases() if c["conversation_id"] == conv_id)


# ------------------------------------------------------------------ signals
def test_signals_detect_theme_escalation_and_churn():
    s = signals.analyze("Worst service, third time I am asking! I will file a chargeback. Refund my speaker.")
    assert s["primary_theme"] == "refund_return"
    assert s["escalation_risk"]["level"] == "high"
    assert "chargeback" in s["escalation_risk"]["evidence"]
    assert s["sentiment"] < 0
    churn = signals.analyze("I will cancel my account and I am switching to another site.", tier="premium")
    assert churn["churn_risk"]["level"] == "high"


def test_signals_feature_request_and_positive_sentiment():
    s = signals.analyze("Great app, thank you! It would be great if you could add delivery slots.")
    assert s["feature_request"]["detected"] and s["sentiment_label"] == "positive"


# ------------------------------------------------------------------ retrieval
def test_grounded_answer_cites_real_sections():
    a = retrieval.answer("How long do card refunds take?")
    assert a["grounded"] and "5 to 7 business days" in a["answer"]
    secs = {s.citation for s in retrieval.index()[0]}
    assert a["citations"] and set(a["citations"]) <= secs


def test_retrieval_refuses_off_topic_questions():
    a = retrieval.answer("What is the capital of France?")
    assert not a["grounded"] and a["confidence"] == "insufficient"


# ------------------------------------------------------------------ pipeline + policy
def test_pipeline_routes_and_decides(client):
    assert case_for("CONV-0001")["decision"] == "approved"            # unused, in window
    assert case_for("CONV-0001")["status"] == "resolved_by_policy"
    assert case_for("CONV-0007")["decision"] == "denied"              # final sale
    laptop = case_for("CONV-0008")                                    # high value -> manager approval
    assert laptop["status"] == "pending_approval"
    assert laptop["required_permission"] == "refund:approve_high_value" and laptop["management_attention"]
    lamp = case_for("CONV-0006")                                      # damaged, no proof -> specialist approval
    assert lamp["required_permission"] == "refund:approve"
    assert case_for("CONV-0017")["department"] == "technical_ops"     # checkout crash
    assert case_for("CONV-0021")["department"] == "refunds"           # double charge
    assert case_for("CONV-0030")["priority"] == "P1"                  # churn risk


def test_every_case_has_trace_spans_and_creation_event(client):
    for case in store.all_cases():
        stages = [t["stage"] for t in store.traces(case["case_id"])]
        assert stages[:4] == ["ingest", "signals", "retrieval", "routing"] and stages[-1] == "persist"
        assert store.events(case["case_id"])[0]["action"] == "created"


# ------------------------------------------------------------------ RBAC
def test_identity_required(client):
    assert client.get("/api/v1/cases").status_code == 401
    assert client.get("/api/v1/cases", headers={"X-User": "mallory"}).status_code == 401


def test_department_scoping(client):
    support = client.get("/api/v1/cases", headers=H["asha.support"]).json()
    assert support and all(c["department"] == "support" for c in support)
    refunds_case = case_for("CONV-0001")["case_id"]
    assert client.get(f"/api/v1/cases/{refunds_case}", headers=H["asha.support"]).status_code == 404
    techops = client.get("/api/v1/cases", headers=H["neha.techops"]).json()
    assert {c["department"] for c in techops} == {"technical_ops"}
    manager = client.get("/api/v1/cases", headers=H["maya.manager"]).json()
    assert len(manager) == len(store.all_cases())


def test_pii_masked_for_roles_without_pii_permission(client):
    support_cases = client.get("/api/v1/cases", headers=H["asha.support"]).json()
    for c in support_cases:
        detail = client.get(f"/api/v1/cases/{c['case_id']}", headers=H["asha.support"]).json()
        blob = json.dumps(detail)
        assert detail["pii_masked"]
        for cust in database.get_customers():
            assert cust["email"] not in blob and cust["name"] not in blob
    full = client.get(f"/api/v1/cases/{case_for('CONV-0001')['case_id']}", headers=H["ravi.refunds"]).json()
    assert not full["pii_masked"] and full["customer"]["email"].endswith("@example.com")


def test_manager_only_endpoints(client):
    for user in ("asha.support", "ravi.refunds", "neha.techops"):
        assert client.get("/api/v1/dashboard", headers=H[user]).status_code == 403
        assert client.get("/api/v1/audit", headers=H[user]).status_code == 403
    m = client.get("/api/v1/dashboard", headers=H["maya.manager"]).json()
    assert m["cases"] == len(synthetic.conversations()) and m["awaiting_human"] >= 1
    assert set(m["pipeline_latency_ms"]) >= {"ingest", "signals", "retrieval", "routing", "policy", "persist"}


# ------------------------------------------------------------------ human in the loop
def test_specialist_approves_standard_escalation_with_audit(client):
    cid = case_for("CONV-0006")["case_id"]
    r = client.post(f"/api/v1/cases/{cid}/actions", headers=H["ravi.refunds"],
                    json={"action": "approve", "note": "Photo received by email, damage confirmed."})
    assert r.status_code == 200 and r.json()["status"] == "approved_by_human"
    ev = store.events(cid)[-1]
    assert (ev["actor"], ev["action"], ev["to_status"]) == ("ravi.refunds", "approve", "approved_by_human")


def test_high_value_needs_manager_authority(client):
    cid = case_for("CONV-0008")["case_id"]
    deny = client.post(f"/api/v1/cases/{cid}/actions", headers=H["ravi.refunds"],
                       json={"action": "approve", "note": "ok"})
    assert deny.status_code == 403
    ok = client.post(f"/api/v1/cases/{cid}/actions", headers=H["maya.manager"],
                     json={"action": "reject", "note": "Opened box; route to inspection first."})
    assert ok.json()["status"] == "rejected_by_human"


def test_action_guards(client):
    cid = case_for("CONV-0006")["case_id"]
    assert client.post(f"/api/v1/cases/{cid}/actions", headers=H["ravi.refunds"],
                       json={"action": "approve", "note": "  "}).status_code == 422
    done = case_for("CONV-0001")["case_id"]
    assert client.post(f"/api/v1/cases/{done}/actions", headers=H["ravi.refunds"],
                       json={"action": "approve", "note": "x"}).status_code == 409
    tech = case_for("CONV-0017")["case_id"]
    r = client.post(f"/api/v1/cases/{tech}/actions", headers=H["neha.techops"],
                    json={"action": "resolve", "note": "Incident fixed in app 4.2.1."})
    assert r.json()["status"] == "resolved"


# ------------------------------------------------------------------ ingestion + SLA + console
def test_ingest_requires_permission_and_creates_case(client):
    conv = {"conversation_id": "CONV-NEW1", "customer_id": "CUST-003", "channel": "email",
            "turns": [{"speaker": "customer", "text": "My refund is not credited and I was charged twice."}]}
    assert client.post("/api/v1/conversations", headers=H["asha.support"], json=conv).status_code == 403
    r = client.post("/api/v1/conversations", headers=H["maya.manager"], json=conv)
    assert r.status_code == 200 and r.json()["department"] == "refunds"


def test_sla_breach_uses_priority_targets(client):
    later = datetime.now(timezone.utc) + timedelta(hours=100)
    m = pipeline.metrics(now=later)
    open_cases = [c for c in store.all_cases() if c["status"] in pipeline.OPEN_STATES]
    assert m["sla_breaches"] == len(open_cases)


def test_console_is_served(client):
    r = client.get("/console")
    assert r.status_code == 200 and "Customer Intelligence Console" in r.text


# ------------------------------------------------------------------ review fixes
def test_bearer_token_mode(client, monkeypatch):
    monkeypatch.setenv("CIP_AUTH", "token")
    monkeypatch.setenv("CIP_API_TOKENS", "tok-manager-0123456789abcdef=maya.manager,short=asha.support")
    assert client.get("/api/v1/me", headers={"X-User": "maya.manager"}).status_code == 401
    assert client.get("/api/v1/me", headers={"Authorization": "Bearer wrong-token-000000000"}).status_code == 401
    assert client.get("/api/v1/me", headers={"Authorization": "Bearer short"}).status_code == 401  # too short, ignored
    r = client.get("/api/v1/me", headers={"Authorization": "Bearer tok-manager-0123456789abcdef"})
    assert r.status_code == 200 and r.json()["role"] == "operations_manager"


def test_demo_mode_refused_in_production(monkeypatch):
    from app.intelligence import rbac
    monkeypatch.setenv("CIP_AUTH", "demo")
    monkeypatch.setenv("CIP_ENV", "production")
    with pytest.raises(RuntimeError):
        rbac.auth_mode()


def test_management_review_only_resolved_by_manager(client):
    flagged = next(c for c in store.all_cases() if c["status"] == "pending_review" and c["department"] == "support")
    body = {"action": "resolve", "note": "Called the customer back."}
    assert client.post(f"/api/v1/cases/{flagged['case_id']}/actions", headers=H["asha.support"], json=body).status_code == 403
    assert client.post(f"/api/v1/cases/{flagged['case_id']}/actions", headers=H["maya.manager"], json=body).json()["status"] == "resolved"


def test_duplicate_and_malformed_ingestion_rejected(client):
    dup = {"conversation_id": "CONV-0001", "customer_id": "CUST-001",
           "turns": [{"speaker": "customer", "text": "overwrite attempt"}]}
    assert client.post("/api/v1/conversations", headers=H["maya.manager"], json=dup).status_code == 409
    assert case_for("CONV-0001")["status"] == "resolved_by_policy"
    bad = dict(dup, conversation_id="../../etc")
    assert client.post("/api/v1/conversations", headers=H["maya.manager"], json=bad).status_code == 422


def test_retrieval_eval_thresholds():
    import sys
    sys.path.insert(0, "evals")
    from run_retrieval_eval import run
    r = run()
    assert r["hit@3"] >= 0.95 and r["hit@1"] >= 0.85 and r["off_topic_refusal"] == 1.0
