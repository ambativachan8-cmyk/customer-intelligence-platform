# E-commerce Customer Intelligence Platform

**Customer-operations software for e-commerce support teams.** Every customer conversation (chat, email or
call) becomes a routed case: an owner, a priority, an SLA target, guidance grounded in company policy, a
policy-controlled decision where one is needed, and a full audit trail.

![Operations console: manager view of a high-value refund awaiting approval](docs/images/console-manager-case.png)

## The problem

Support teams at online retailers handle large volumes of refund, delivery, billing and technical
conversations. Three things go wrong at scale:

- **Routing:** urgent, angry or churn-risk customers wait in the same queue as routine questions.
- **Consistency:** agents apply refund policy unevenly.
- **Control:** "AI agents" either do too little or are trusted with decisions they should not make.

This platform treats AI as one controlled component inside a governed operations workflow, not as the
decision maker.

**Intended users:** support agents, refund specialists, technical-operations engineers and operations
managers.

## What it does

| Capability | What happens |
|---|---|
| **Conversation intelligence** | Scores every conversation for theme, sentiment, escalation risk, churn risk and feature requests, and shows the words that triggered each score |
| **Departmental routing** | Routes each case to support, refunds, technical operations or management, with P1–P3 priority and SLA targets; legal threats, chargebacks, high-value orders and at-risk premium customers get management attention |
| **CRM and order integration** | Ties each conversation to the customer record and the order it concerns |
| **Policy-controlled decisions** | A deterministic refund-policy engine decides (approve, deny, store credit, warranty, already cancelled, or escalate). The LLM never decides |
| **Grounded guidance** | Retrieves the relevant policy or SOP section for each case and answers questions with a citation for every sentence. It refuses when evidence is thin instead of guessing |
| **Human approval** | Escalated refunds wait for a person. Specialists approve up to a value threshold; managers approve above it and for customers flagged for refund abuse. Every action needs a reason and is audited |
| **Permission-aware access** | Each role sees only its department's queue; customer PII is masked for roles that do not need it |
| **Operations visibility** | Dashboard of volumes, decision mix, SLA breaches and per-stage latency, built from traces of every pipeline stage |
| **Customer-facing agent** | A LangGraph refund agent with CRM and order tools serves customers in chat, under the same policy engine |

## Architecture

```mermaid
flowchart LR
  C[Customer conversation<br/>chat · email · call] --> S[Signals<br/>theme · sentiment<br/>escalation · churn]
  S --> R[Grounded retrieval<br/>policy + SOP, cited]
  R --> RT[Routing<br/>department · priority · SLA]
  RT --> P{Refund case?}
  P -- yes --> PE[Deterministic policy engine<br/>CRM + order records]
  P -- no --> Q
  PE -- auto-resolved --> A[(Case + audit trail<br/>+ trace spans)]
  PE -- escalated --> Q[Role-scoped queues]
  Q --> H[Human action<br/>approve · reject · resolve<br/>authority by role and value]
  H --> A
  A --> D[Operations dashboard]
```

**Key design decisions:**
- **Deterministic where it matters.** Refund decisions, routing and permissions are plain code with tests;
  the language model only phrases replies in the customer chat.
- **Evidence before answers.** Retrieval needs both a score threshold and at least two distinct query
  terms in the evidence, so a single incidental word cannot ground an answer.
- **Least privilege by default.** Token authentication, department scoping, value-based approval
  authority, and PII masking enforced server-side, not in the UI.
- **Observable by construction.** Every pipeline stage writes a timed trace span; the dashboard reads
  those traces.

## Screenshots

| Support agent: scoped queue, masked PII, grounded guidance | Cited answer from the knowledge base |
|---|---|
| ![Support agent view](docs/images/console-support-agent.png) | ![Knowledge-base answer with citations](docs/images/console-knowledge-answer.png) |

## Enterprise use cases

- **Refund operations:** consistent policy application with human approval for high-value or risky cases.
- **Escalation management:** surface legal threats, chargeback risk and repeat contacts within the SLA.
- **Churn prevention:** flag at-risk premium customers for management before they leave.
- **Agent assist:** give every agent the exact policy text that applies, with citations.
- **Operations reporting:** decision mix, SLA breaches and pipeline health for team leads.

## Technology

**Backend:** Python, FastAPI, Pydantic, SQLite.
**AI:** LangGraph (customer agent), optional OpenAI or local Ollama for phrasing.
**Retrieval:** BM25 with a domain thesaurus and evidence gating.
**Frontends:** Next.js and TypeScript (customer chat), HTML/JS operations console.
**Testing:** pytest.

## Run the demo

```bash
cd backend
python -m venv .venv && .venv/bin/pip install -r requirements.txt
CIP_AUTH=demo .venv/bin/uvicorn app.main:app --port 8000
```

On Windows (PowerShell):

```powershell
python -m venv .venv; .venv\Scripts\pip install -r requirements.txt
$env:CIP_AUTH="demo"; .venv\Scripts\uvicorn app.main:app --port 8000
```

Then open:
- `http://localhost:8000/console` for the operations console. Switch roles in the header to see each
  team's view.
- `http://localhost:8000/docs` for the API.

The synthetic dataset loads on first start.

## Evaluate it

```bash
cd backend
python -m pytest -q                     # agent, policy, platform, security and retrieval-threshold tests
python evals/run_retrieval_eval.py      # retrieval hit@1 / hit@3 and off-topic refusal
```

Identity modes, roles, the API reference, evaluation results and test coverage are in
[docs/ENGINEERING.md](docs/ENGINEERING.md). The customer-facing refund agent is documented in
[docs/REFUND_AGENT.md](docs/REFUND_AGENT.md).

## Scope and limitations

- **Demonstration environment:** synthetic data only (fictional customers, orders, conversations and
  policies). Not deployed publicly.
- **Identity:** bearer tokens, or a demo header for the local console. SSO/OIDC would map onto the same
  roles.
- **Retrieval:** lexical (BM25). An embedding re-ranker would improve recall on paraphrased questions. The
  retrieval eval set is small and written against this knowledge base.
- **Storage:** SQLite. PostgreSQL is the production path.

## Lineage

The platform unifies three earlier pieces of work:
- the RefundPilot policy-bound refund agent (this repository's history);
- the conversation-signal model from
  [Transcript Intelligence](https://github.com/ambativachan8-cmyk/transcript-intelligence-ai);
- the evidence-gated retrieval pattern from AI News Intel.
