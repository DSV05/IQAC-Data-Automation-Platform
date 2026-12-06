<div align="center">

# 🎓 IQAC Data Automation Platform

### From scattered institutional records to structured, searchable, actionable insights.

A full-stack platform for streamlining **Internal Quality Assurance Cell (IQAC)** data management, validation, reporting, and academic quality workflows.

[![React](https://img.shields.io/badge/React-18-149ECA?logo=react&logoColor=white)](https://react.dev/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://docs.docker.com/compose/)

**[Features](#-key-features) · [Tech Stack](#-tech-stack) · [Getting Started](#-getting-started) · [Architecture](#-architecture) · [API](#-api-documentation)**

</div>

---

## 📖 Overview

The **IQAC Data Automation Platform** is designed to support institutional quality-assurance work at **Ganpat University** by bringing data collection, validation, workflows, reporting, and AI-assisted exploration into one application.

Instead of managing academic and administrative records through disconnected spreadsheets and manual follow-ups, the platform provides a central interface and API for working with structured data, documents, and reports.

> **Goal:** Reduce repetitive data-handling work, improve consistency, and make institutional information easier to find, review, and report.

## ✨ Key Features

| Area | Capabilities |
| --- | --- |
| 🔐 **Authentication** | Login and account-related API workflows |
| 🗂️ **Master Data** | Centralized reference and institutional data management |
| 📤 **Data Uploads** | Upload and process institutional data files |
| ✅ **Validation** | Data validation and quality-check workflows |
| 📊 **Dashboard** | Visual summaries and data exploration |
| 🔎 **Global Search** | Search across available platform data |
| 🤖 **AI Search** | Natural-language data queries using a configured AI provider |
| 📚 **RAG Chatbot** | Retrieval-augmented question answering over uploaded documents |
| 📑 **Reports** | Report-generation workflows |
| 🧾 **Excel Automation** | Excel templates and auto-fill functionality |
| 🔄 **Workflow** | Data review and workflow management |
| 🔔 **Notifications** | Notification management and scheduled deadline/missing-data checks |
| 🕵️ **Audit** | Audit-related records and activity tracking |
| 🧩 **Custom Columns** | Support for configurable data fields |

These modules are represented in the repository's frontend pages, backend services, and API routes. Feature availability may depend on configuration and development progress.

## 🛠️ Tech Stack

| Layer | Technologies |
| --- | --- |
| **Frontend** | React 18, TypeScript 5, Vite 5, Tailwind CSS |
| **Frontend tooling** | React Router, TanStack Query, TanStack Table, Zustand, React Hook Form, Zod, Chart.js |
| **Backend** | Python 3.12, FastAPI, Pydantic, SQLAlchemy (async), Alembic |
| **Database** | PostgreSQL 16 with `asyncpg` |
| **Cache / infrastructure** | Redis 7, Docker Compose, Nginx |
| **Data processing** | Pandas, OpenPyXL, XlsxWriter |
| **AI / document search** | OpenAI or Ollama configuration, LangChain, FAISS, PyPDF |
| **Scheduling** | APScheduler |
| **Testing** | Pytest, pytest-asyncio |

## 🏗️ Architecture

```mermaid
flowchart TD
    U[IQAC Staff / Institutional Users] --> F[React + TypeScript Frontend]
    F --> A[FastAPI REST API]
    A --> P[(PostgreSQL)]
    A --> R[(Redis)]
    A --> S[Uploads and Reporting Services]
    A --> AI[AI Search / Document Q&A]
    AI --> L[OpenAI or Ollama]
    AI --> V[FAISS Document Index]
    A --> N[Notifications and Scheduled Checks]
```

The backend exposes versioned endpoints under `/api/v1`. PostgreSQL stores structured data; Redis is available as supporting infrastructure; uploaded files and RAG indexes use application storage.

## 🚀 Getting Started

### Prerequisites

The recommended development setup uses **Docker** and **Docker Compose**. Install both before proceeding.

### 1. Clone the repository

```bash
git clone https://github.com/DSV05/IQAC-Data-Automation-Platform.git
cd IQAC-Data-Automation-Platform
```

### 2. Configure your environment

```bash
cp .env.example .env
```

Open `.env` and configure at least the database password and application secret:

```dotenv
ENVIRONMENT=development
POSTGRES_USER=iqac_user
POSTGRES_PASSWORD=replace_with_a_strong_password
POSTGRES_DB=iqac_db
SECRET_KEY=replace_with_a_random_secret
ALLOWED_ORIGINS=http://localhost:5173,http://localhost:80
```

Generate a secret with:

```bash
openssl rand -hex 32
```

The repository includes optional settings for SMTP email, AI models, Ollama, and document retrieval. Set `OPENAI_API_KEY` if using the OpenAI provider, or configure Ollama for local model use.

**Security:** Never commit your populated `.env` file, API keys, database credentials, or user-uploaded institutional records. Review all example configuration values before deployment.

### 3. Start the application

```bash
docker compose up --build -d
```

The Compose configuration starts the database, Redis, backend, and frontend. Check their status:

```bash
docker compose ps
docker compose logs -f backend
```

### 4. Open the services

| Service | Development URL |
| --- | --- |
| **Frontend** | http://localhost:5173 |
| **Backend API** | http://localhost:8000 |
| **Interactive API docs** | http://localhost:8000/api/docs |
| **Alternative API docs** | http://localhost:8000/api/redoc |
| **Health check** | http://localhost:8000/health |

API documentation routes are enabled in non-production mode. If your database schema is not initialized automatically, apply the Alembic migrations:

```bash
docker compose exec backend alembic upgrade head
```

### 5. Stop the stack

```bash
docker compose down
```

To preserve your PostgreSQL and upload data, **do not** add `-v` unless you intentionally want to remove Compose-managed volumes.

## 💻 Local Development

For frontend-only development, install **Node.js 20** and run:

```bash
cd frontend
npm ci
npm run dev
```

Other frontend checks:

```bash
npm run build
npm run type-check
npm run lint
```

For backend development, use **Python 3.12**, a running PostgreSQL instance, and the appropriate local environment variables:

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

On Windows, activate the virtual environment with `.venv\Scripts\activate`. For a host-based backend, configure `DATABASE_URL` to point to the host-accessible database rather than the Docker-only hostname `db`.

## 🗃️ Project Structure

```text
IQAC-Data-Automation-Platform/
├── backend/
│   ├── app/
│   │   ├── api/v1/          # Versioned API routes and endpoints
│   │   ├── core/            # Settings and shared infrastructure
│   │   ├── db/              # Database connectivity
│   │   ├── models/          # Database models
│   │   ├── repositories/    # Data access
│   │   ├── schemas/         # Request/response schemas
│   │   ├── services/        # Business logic and automation
│   │   └── main.py          # FastAPI application
│   ├── alembic/             # Database migrations
│   ├── tests/               # Backend tests
│   ├── requirements.txt
│   └── Dockerfile
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   ├── hooks/
│   │   ├── pages/           # Feature pages
│   │   ├── services/
│   │   ├── store/
│   │   └── types/
│   ├── package.json
│   └── Dockerfile
├── nginx/                   # Reverse proxy configuration
├── scripts/                 # Initialization scripts
├── .env.example             # Environment variable template
├── docker-compose.yml
└── README.md
```

## 🔌 API Documentation

The backend registers these API groups under `/api/v1`:

`/auth` · `/master` · `/uploads` · `/validation` · `/dashboard` · `/ai-search` · `/rag` · `/reports` · `/excel-templates` · `/workflow` · `/notifications` · `/audit` · `/global-search` · `/custom-columns`

For request bodies, authentication details, and endpoint responses, use the generated **[Swagger UI](http://localhost:8000/api/docs)** after starting the backend.

## 🧪 Testing

The backend includes automated tests. Run them inside the backend container:

```bash
docker compose exec backend pytest
```

Or, from a configured local backend environment:

```bash
cd backend
pytest
```

Some tests may need a configured test database or other services. Check test-specific setup before running against real institutional data.

## 🔒 Security & Data Responsibility

Because this platform handles institutional information, deployments should use strong credentials, appropriately restricted user access, secure transport, and carefully managed backups.

- Replace all development secrets and default database passwords.
- Restrict database and Redis exposure in production.
- Configure the correct CORS origins and SMTP settings.
- Avoid uploading real institutional or personal data to third-party AI providers without authorization.
- Validate access controls and data retention policies before production use.

**Note:** The supplied Compose file targets development; production use requires additional configuration and security review.

## 🤝 Contributing

Contributions, bug reports, and suggestions are welcome.

1. Fork the repository and create a descriptive feature branch.
2. Make focused changes and add or update relevant tests.
3. Run the applicable checks.
4. Open a pull request describing the change and how it was tested.

Use the repository's **[Issues](https://github.com/DSV05/IQAC-Data-Automation-Platform/issues)** page to report defects or propose improvements.

## 👨‍💻 Maintainer

Developed and maintained by **[DSV05](https://github.com/DSV05)**.

---

<div align="center">

**Making institutional quality-assurance data easier to manage, validate, and understand.**

⭐ If you find this project useful, consider starring the repository.

</div>
