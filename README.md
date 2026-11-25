# E-commerce Customer Intelligence Platform

Customer-operations software for an e-commerce support organization. Every customer conversation
(chat, email or call transcript) is turned into a routed, policy-checked case:

```
conversation ─► signals ─► grounded retrieval ─► department routing ─► refund policy engine
            (theme, sentiment,  (BM25 over policy    (support, refunds,     (deterministic, 11 checks,
             escalation, churn)  and SOPs, cited)     technical ops, mgmt)   6 outcomes)
                                                                │
          case + audit trail + trace spans ◄─────────────────────┘
                     │
   role-scoped queues ─► human approval (authority by role and order value) ─► audit log ─► dashboard
```

Everything runs on **synthetic demonstration data**: 15 mock CRM customers, 16 orders, 32 customer
conversations and a synthetic policy and SOP knowledge base. No real customer data is used.

## What it does

| Capability | How |
|---|---|
| Conversation intelligence | Deterministic theme, sentiment, escalation-risk, churn-risk and feature-request scoring, with the terms that triggered each score (`app/intelligence/signals.py`) |
| Grounded retrieval | BM25 over policy and SOP sections; extractive answers with a citation per sentence; refuses below a confidence threshold (`retrieval.py`) |
| Departmental routing | Support, refunds, technical operations, plus a management-attention flag for legal/chargeback threats, premium churn risk, high-value orders and abuse flags; P1–P3 priority with SLA targets (`pipeline.py`) |
| Policy-controlled decisions | The refund policy engine decides: approved, denied, store credit, warranty support, already cancelled, or escalated. The LLM never decides (`app/policy.py`) |
| Permission-aware access | Four roles with department scoping and permissions; PII masked for roles without `pii:read` (`rbac.py`) |
| Human escalation | Escalated refunds wait in an approval queue; specialists approve up to the high-value threshold, managers above it and for abuse-flagged customers; every action needs a reason and is audited |
| Observability | Every pipeline stage is timed and stored as a trace span; the dashboard reports volumes, decisions, SLA breaches and per-stage latency (avg/p95) |
| Customer-facing agent | The original LangGraph refund agent (10-node state graph, CRM and order tools, LLM optional) still powers `/chat` (see [docs/REFUND_AGENT.md](docs/REFUND_AGENT.md)) |

## Identity and roles

| Mode | Set with | How a caller is identified |
|---|---|---|
| `token` (default) | `CIP_AUTH=token`, `CIP_API_TOKENS="token=user_id,..."` | `Authorization: Bearer <token>`, compared in constant time; tokens shorter than 16 characters are ignored |
| `demo` | `CIP_AUTH=demo` | `X-User` header, used by the console's role switcher. Refused at startup when `CIP_ENV=production` |

SSO/OIDC would map identity-provider claims onto the same users. The authorization checks do not change.

| User | Role | Sees | Can |
|---|---|---|---|
| `asha.support` | support_agent | support queue, PII masked | resolve, search knowledge base |
| `ravi.refunds` | refunds_specialist | refunds queue | approve/reject escalations up to the high-value threshold |
| `neha.techops` | tech_ops_engineer | technical-ops queue, PII masked | resolve |
| `maya.manager` | operations_manager | everything | high-value approvals, management reviews, reassign, dashboard, audit, ingest |

## Run it

```bash
cd backend
python -m venv .venv && .venv/bin/pip install -r requirements.txt
CIP_AUTH=demo .venv/bin/uvicorn app.main:app --port 8000
```

Open `http://localhost:8000/console` for the operations console, or `http://localhost:8000/docs` for the
API. On first start the synthetic dataset is loaded automatically (`CIP_AUTH=demo` is needed for the
console; `CIP_AUTOLOAD=0` disables the dataset). `POST /api/v1/demo/reset` (manager) reloads it.

## API (`/api/v1`)

| Endpoint | Purpose |
|---|---|
| `GET /me` | Current user |
| `GET /cases`, `GET /cases/{id}` | Role-scoped case list and detail |
| `POST /cases/{id}/actions` | `approve`, `reject`, `resolve` or `reassign`, with a required `note` |
| `GET /kb/answer?q=` | Grounded answer from the knowledge base |
| `GET /dashboard` | Operations metrics (manager) |
| `GET /audit` | Audit trail (manager) |
| `POST /conversations` | Ingest a conversation (duplicate ids return 409) |
| `POST /demo/reset` | Reload the synthetic dataset (manager) |

## Retrieval quality

`python evals/run_retrieval_eval.py` scores retrieval on 20 labelled questions and 4 off-topic ones.

| Metric | Result |
|---|---|
| hit@1 | **0.90** |
| hit@3 | **1.00** |
| Off-topic refusal | **1.00** |

An answer needs a BM25 score threshold **and** at least two distinct query terms in the evidence, so one
incidental word cannot ground an answer. The eval set is small and written against this synthetic
knowledge base; treat it as a regression gate, not a benchmark.

## Tests

```bash
cd backend && python -m pytest -q
```

97 tests: 76 for the refund agent and policy engine, and 21 for the platform:
- signals and retrieval;
- routing and policy outcomes;
- bearer-token and demo authentication, including refusal of demo mode in production;
- RBAC scoping, plus an exhaustive check that no unmasked PII reaches a support agent;
- approval authority, management-review and action guards;
- duplicate and malformed ingestion;
- SLA breaches, trace coverage and the retrieval eval thresholds.

Tests never call an LLM.

## Scope and limits

- Synthetic data only; all names and emails are fictional.
- Identity is bearer tokens or a demo header, not SSO.
- Retrieval is lexical (BM25). An embedding reranker would improve recall on paraphrased questions.
- SQLite storage. PostgreSQL would be the production store.
- Not deployed publicly yet.

## Lineage

This platform unifies three earlier implementations:
- the RefundPilot policy-bound refund agent (this repository's history);
- the signal model from [Transcript Intelligence](https://github.com/ambativachan8-cmyk/transcript-intelligence-ai);
- the evidence-gated retrieval pattern from AI News Intel.
