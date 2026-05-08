<div align="center">

# 🚀 LeadFlow AI

**AI-Powered B2B Customer Outreach Platform for Cross-Border E-Commerce**

*Built from a Software Tester's Perspective — 20+ Years of Testing Experience Meets Modern AI Engineering*

[![Status](https://img.shields.io/badge/status-production-brightgreen)]()
[![Code Size](https://img.shields.io/badge/code-41%2C809%20lines-blue)]()
[![Stack](https://img.shields.io/badge/stack-Flask%20%7C%20MySQL%20%7C%20Gemini-orange)]()
[![License](https://img.shields.io/badge/license-Proprietary-red)]()

[Live Demo](#-live-demo) · [Features](#-features) · [Architecture](#-architecture) · [AI Testing Approach](#-ai-testing-approach) · [Tech Stack](#-tech-stack)

</div>

---

## 📖 About

**LeadFlow AI** is a full-featured B2B lead generation and customer outreach platform, built specifically for **cross-border e-commerce companies** (initially targeting GPS tracking device exporters). It integrates **Google Gemini API** across 7 distinct AI tasks — from customs data extraction to email composition — providing an end-to-end pipeline from raw lead discovery to multi-channel marketing.

### Why I Built This

As a software engineer with **20+ years of testing experience** transitioning into **AI Quality Engineering**, I built this not just as a working CRM, but as a **real-world testbed for AI application engineering**:

- **7 production AI tasks** spanning text extraction, vision OCR, scoring, and content generation
- **40+ database tables** modeling realistic B2B sales workflows
- **41,809 lines of code** across backend services, frontend templates, and integrations
- A platform where **prompt engineering, output validation, fallback strategies, and AI observability** are first-class concerns

This project demonstrates not just AI integration capability, but **a tester's perspective on AI quality** — something most "vibe-coded" AI demos lack.

---

## 🎬 Live Demo

🔗 **[mymailbot.top](https://mymailbot.top)** *(Demo accounts coming soon)*

📹 **[Demo Video on YouTube](#)** *(5-minute walkthrough — link to be added)*

> **Demo Accounts** *(coming soon)*:
> - `super_admin / Demo@2026` — Full access
> - `admin / Demo@2026` — Most operations, restricted system settings  
> - `guest / Demo@2026` — Read-only browsing
>
> **Note**: AI Workbench runs in demo mode (cached results). See the demo video for live AI processing.

---

## ✨ Features

### 🤖 AI-Powered Capabilities

| # | Feature | AI Engine | Purpose |
|---|---------|-----------|---------|
| 1 | **AI Lead Cleaning** | Gemini Text | Extract structured customer data from messy sources |
| 2 | **AI Decision-Maker Scoring** | Gemini Text | 6-tier badge system identifying purchasing decision-makers |
| 3 | **AI Email Drafting** | Gemini Text | Generate personalized cold outreach emails |
| 4 | **AI Email Polishing** | Gemini Text | 5 tone styles × 2 languages (CN/EN) |
| 5 | **AI Image Recognition** | Gemini Vision | Extract contacts from Instagram screenshots |
| 6 | **AI Customs Data Extraction** | Gemini Text | Parse customs declarations into structured leads |
| 7 | **AI Web Page Extraction** | Gemini Text | Extract company info from arbitrary HTML |

### 📥 Lead Acquisition (5 Sources, Unified Pipeline)

- **Customs Data Import** — Parse trade declarations (importer/exporter records)
- **Keyword Search** — Search engine integration for niche prospect discovery  
- **URL Crawling** — Auto-extract leads from company websites (single page or deep crawl)
- **Excel Bulk Import** — Standard spreadsheet ingestion with column auto-mapping
- **Image Recognition** — OCR + AI extraction from social media screenshots

All 5 sources funnel into a **unified AI lead-cleaning pipeline** with batch review, dedup detection, and 3-mode import (standard / new-only / overwrite).

### 📧 Marketing Channels

- **Email Marketing** — Template management, batch campaigns, open tracking, click tracking, follow-up automation
- **WhatsApp Marketing** — Template management with admin-mock approval, 5-step campaign wizard, scheduled sending, delivery logs

### 🔧 Operational Modules

- **Customer & Lead Management** — Full CRM with detail views, follow-up timeline, tagging
- **Hunter.io Integration** — Email discovery from company domains
- **Reminder Center** — Email-level follow-up tracking (today / overdue / scheduled / birthdays)
- **Statistics Dashboard** — Conversion funnels, channel attribution, sales pipeline visualizations
- **Audit Logs** — Complete operation history with raw SQL/ORM differentiation
- **Permission Management** — 4-role RBAC (Super Admin / Admin / Operator / Guest) with per-user override and data-scope control (all data vs. own data)

---

## 🏗 Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                         Frontend Layer                           │
│   Jinja2 Templates · Vanilla JS · Drawer/Modal Component System │
└────────────────────────┬────────────────────────────────────────┘
                         │ HTTPS (Nginx)
┌────────────────────────▼────────────────────────────────────────┐
│                      Application Layer (Flask)                   │
│  ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐           │
│  │ Customer │ │  Email   │ │ WhatsApp │ │   AI     │           │
│  │   CRM    │ │ Campaign │ │ Campaign │ │ Workbench│           │
│  └──────────┘ └──────────┘ └──────────┘ └──────────┘           │
│  ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐           │
│  │ Reminder │ │Statistics│ │   Audit  │ │  RBAC    │           │
│  │  Center  │ │ Dashboard│ │   Logs   │ │ System   │           │
│  └──────────┘ └──────────┘ └──────────┘ └──────────┘           │
└──────┬──────────────┬──────────────┬───────────────┬───────────┘
       │              │              │               │
       ▼              ▼              ▼               ▼
┌──────────┐  ┌──────────────┐ ┌──────────┐  ┌──────────────┐
│  MySQL   │  │ Gemini API   │ │Hunter.io │  │ Aliyun Email │
│ 40+ tabs │  │ Text+Vision  │ │  Email   │  │   DirectMail │
└──────────┘  └──────────────┘ └──────────┘  └──────────────┘
```

**Deployment**: Alibaba Cloud ECS · Nginx Reverse Proxy · Gunicorn (max-requests 500 + 3GB swap) · Baota Panel

---

## 🧪 AI Testing Approach

This is the **most critical aspect** of this project from a Quality Engineering perspective. Each AI integration was built with explicit testability and reliability concerns:

### 1. Structured Output Enforcement

Every AI task uses **JSON-structured output** with explicit schema definitions in prompts. Failed parses are caught and routed to fallback handling — never propagated as silent corruption.

```python
# Example: Lead extraction with schema-enforced JSON output
{
  "company": "string (required, max 200)",
  "contact": "string|null",
  "email": "string|null (validated)",
  "country": "string|null",
  "confidence": "float (0-1)"
}
```

### 2. Prompt Versioning & A/B Testing Capability

Prompts are stored in `system_configs` (DB-backed) rather than hardcoded — enabling:
- Live prompt iteration without redeployment
- A/B comparison across model versions
- Rollback when newer prompts regress

### 3. Multi-Tier Fallback Strategy

Image recognition originally used a 3-tier fallback (Baidu OCR → Tencent OCR → Excel match). After empirical evaluation showed **Gemini Vision outperformed both OCRs** for Instagram screenshots, the architecture was simplified to Gemini-first. This is **measurement-driven design**, not assumption.

### 4. Rate Limiting & Cost Awareness

- Configurable model selection (`gemini_model` in DB) — flexible model upgrades
- Retry logic with exponential backoff (`gemini_max_retries`)
- Per-request rate limiter (max 5 calls/minute, 1 worker)
- Configurable retry counts per failure type

### 5. Operation Logging for AI Calls

Every AI invocation writes an `operation_log` entry with raw input, raw output, and parse status — providing **AI observability** for debugging hallucinations, format drift, and silent regressions.

### 6. Validation at Domain Boundaries

AI output is **never trusted** — every field passes through:
- Type validation (e.g., `parse_number()` for numeric fields)
- Domain validation (e.g., email format, country normalization)
- Size limits (e.g., text fields truncated to column limits)

### Future Work (Roadmap)

- [ ] **Formalized AI evaluation dataset** (200+ labeled samples per task)
- [ ] **Automated regression tests** on prompt changes (pytest + custom matchers)
- [ ] **AI metrics dashboard** (success rate, latency, token cost trends)
- [ ] **Prompt injection security tests**

---

## 🛠 Tech Stack

### Backend
- **Flask** + **SQLAlchemy** + **MySQL 8.0**
- **Werkzeug** (password hashing — standardized across all modules)
- **Gunicorn** (WSGI server with `--max-requests 500 --max-requests-jitter 50`)
- **Threading** (background task scheduler for WhatsApp campaigns)

### Frontend  
- **Vanilla JavaScript** (no framework — deliberate choice for control & performance)
- **Jinja2** templates with `{% raw %}` JS isolation
- Custom **Drawer/Modal/Toast** component system (no UI library dependency)
- Reactive list views with debounced search and polling for live status

### AI & External APIs
- **Google Gemini API** — `gemini-3.1-flash-lite-preview` (high RPD), with model fallback
- **Hunter.io API** — Domain & Email Finder integration
- **Aliyun DirectMail** — Production email delivery service

### Infrastructure
- **Alibaba Cloud ECS** (Ubuntu)
- **Nginx** reverse proxy with HTTPS
- **Baota Panel** for server management
- **Domain**: mymailbot.top (configured A record + SSL)

### Code Statistics
- **41,809** total lines of code
- **40+** database tables
- **11** core feature modules
- **20+** Python blueprint files
- **30+** HTML templates

---

## 📸 Screenshots

> *Screenshots coming soon — to be embedded after demo deployment*

<details>
<summary><b>📊 AI Workbench — Lead Cleaning Pipeline</b></summary>
<br>
<i>Screenshot placeholder</i>
</details>

<details>
<summary><b>📧 Email Campaign Management</b></summary>
<br>
<i>Screenshot placeholder</i>
</details>

<details>
<summary><b>📱 WhatsApp Campaign — 5-Step Wizard</b></summary>
<br>
<i>Screenshot placeholder</i>
</details>

<details>
<summary><b>🔐 Permission Management</b></summary>
<br>
<i>Screenshot placeholder</i>
</details>

<details>
<summary><b>📈 Statistics Dashboard</b></summary>
<br>
<i>Screenshot placeholder</i>
</details>

---

## 🎯 What This Project Demonstrates

For Hiring Managers in **AI Testing / Quality Engineering / SDET** roles:

- ✅ **End-to-end AI application engineering** — not a tutorial-grade demo
- ✅ **Tester's eye for failure modes** — fallback chains, output validation, observability
- ✅ **Production deployment experience** — Nginx, Gunicorn, swap config, server stability
- ✅ **Database design at scale** — 40+ tables with proper relationships
- ✅ **Real complexity** — multi-source pipelines, async tasks, role-based permissions
- ✅ **Self-directed problem-solving** — designed, built, deployed, and maintained solo
- ✅ **20+ years of testing background** combined with modern AI engineering

---

## 👤 About the Author

**Connie**  
*Toronto, ON, Canada · Permanent Resident*

🧪 **20+ years** of software testing experience  
   *(Selenium, Playwright, Postman, JMeter, automation frameworks)*  
🤖 Transitioning to **AI Quality Engineering** — completed AI Test Engineering bootcamp (2024)  
📋 **PMP** certified · **AI Trainer** certified  
📚 Currently pursuing **AI Product Manager** certification (2025)

**Open to opportunities in**:
- AI Testing / AI Quality Engineering
- SDET / Test Automation Engineering  
- Hybrid roles in AI applications quality

📧 *Contact via GitHub: [@connie25](https://github.com/connie25)*  
💼 *LinkedIn: https://www.linkedin.com/in/connie-mei-37a32a396

---

## 📜 License

This project is proprietary. The code is shared on GitHub for portfolio review purposes only and is **not licensed for use, modification, or redistribution** without explicit written permission from the author.

For licensing inquiries, please contact via GitHub.

---

<div align="center">

**Built with curiosity, 20 years of testing instinct, and ☕**

⭐ *If you find this project interesting, a star would mean a lot*

</div>
