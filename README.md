<div align="center">

# 🛡️ FinTech Fraud Service — CI

### Python FastAPI real-time fraud scoring — explainable rules, ALLOW / REVIEW / BLOCK decisions, built for sub-second responses.

![Python](https://img.shields.io/badge/Python-FastAPI-3776AB?style=for-the-badge&logo=python) ![Rules](https://img.shields.io/badge/Rules-rules-v1-7C3AED?style=for-the-badge) ![Metrics](https://img.shields.io/badge/Metrics-Prometheus-E6522C?style=for-the-badge&logo=prometheus) ![CI](https://img.shields.io/badge/CI-GitHub%20Actions-2088FF?style=for-the-badge&logo=githubactions)

</div>

---

## 📖 Overview

The Fraud Service scores every transaction in real time before money moves. A transparent, explainable rules engine (`rules-v1`) evaluates amount, geography and velocity signals and returns a 0–100 risk score with an ALLOW, REVIEW or BLOCK decision. Stateless by design — no database — so it scales horizontally with zero coordination.

## 🏗️ Architecture

![Architecture](docs/diagrams/fraud-scoring-architecture.svg)

## 🔄 How It Works

1. A scoring request arrives with amount, country and account context.
2. Rules evaluate: high-amount threshold, home-country check, transaction velocity window.
3. Signals combine into a 0–100 risk score with human-readable reasons.
4. Score < 40 → ALLOW, 40+ → REVIEW, 70+ → BLOCK (thresholds configurable).
5. Prometheus metrics record decision rates for alerting on fraud spikes.

## 🧰 Tech Stack

| Component | Technology |
|---|---|
| Language | Python + FastAPI |
| Engine | Explainable rules (`rules-v1`) |
| State | Stateless, in-memory velocity |
| Metrics | Prometheus `/metrics` |
| Probes | `/healthz`, `/readyz` |
| Registry | Amazon ECR `fintech-fraudservice` |

## 📁 Repository Structure

```text
app/                 FastAPI application + scoring rules
tests/               unit tests for rules and API
.github/workflows/   CI caller workflow
```

## ⚙️ Environments & Configuration

| Item | Value | Notes |
|---|---|---|
| `PORT` | 8080 | HTTP listen port |
| `MODEL_VERSION` | rules-v1 | Scoring engine version |
| `REVIEW_THRESHOLD` | 40 | Score needing review |
| `BLOCK_THRESHOLD` | 70 | Score blocked outright |
| `HOME_COUNTRY` | CA | Expected customer country |

## 🚀 CI/CD & GitOps Flow

![Flow](docs/diagrams/fraud-scoring-flow.svg)

Same enterprise pipeline standard: reusable build with tests and security scans, container image build + Trivy scan + ECR push, then CD repo trigger with the new tag. Images only from merged code.

## 🔐 Security

Input size limits, debug endpoints off by default, Gitleaks/Trivy/SonarCloud gates, OIDC AWS authentication, non-root container.

## 📊 Observability

`/metrics` decision counters, `/healthz` + `/readyz`, structured JSON logs.

## 🏁 Getting Started

```bash
uvicorn app.main:app --port 8080
curl localhost:8080/healthz
```

## 🏆 Project Highlights

- ⭐ Explainable fraud decisions — every score has reasons
- ⭐ Stateless and horizontally scalable
- ⭐ Configurable thresholds without code changes
- ⭐ Real-time protection before money moves

---

<div align="center">

**Part of the FinTech Enterprise Platform** — microservices, GitOps delivery, and a full Kubernetes platform, built end to end.

</div>
