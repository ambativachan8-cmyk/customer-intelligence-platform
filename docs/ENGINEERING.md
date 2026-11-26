# Engineering notes

Supporting detail for the [README](../README.md): identity modes, roles, API, retrieval evaluation and tests.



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

