# CareerForge AI

A job search workspace that tailors your LaTeX resume to each job, writes cover letters, and tracks applications. Built with FastAPI, Supabase and Groq, with a plain JavaScript frontend and no build step.

## Features

| Area | What you can do |
| --- | --- |
| **Master resumes** | Upload PDF, DOCX or TEX (up to 10 MB), edit the LaTeX, restore earlier revisions |
| **Job workspaces** | Paste a job description and get a separate resume, cover letter, analysis and notes for that role |
| **AI assistance** | Optimize the resume, draft a cover letter, request edits, ask questions, fix LaTeX errors, trim projects |
| **ATS analysis** | See estimated keyword coverage of your resume against the job description |
| **Editor and preview** | CodeMirror editor, server-side LaTeX compilation, in-browser PDF preview |
| **Application tracker** | Move jobs through Draft, Applied, Assessment, Interview, Offer and Rejected |
| **Knowledge base** | Store verified projects, skills, achievements, certifications and publications for the AI to draw on |
| **Accounts and backup** | Email/password sign-in, per-account records, ZIP export of your library |

### How the AI is kept honest

- Optimization and assistant edits change numbered text fields only, so your template, links and custom commands stay as they are.
- Only your master resume and knowledge base entries count as evidence about you.
- Number and skill checks help catch unsupported claims.
- Rewrites and corrections are applied only after you review them.

These checks reduce mistakes but cannot verify every claim. Read the output before you send it.

## Architecture

```mermaid
flowchart LR
    UI["Browser<br/>HTML, CSS, JavaScript"] --> API["FastAPI"]
    API --> AUTH["Supabase Auth"]
    API --> STORE{"Secret key set?"}
    STORE -- yes --> CLOUD["Supabase Postgres<br/>and private Storage"]
    STORE -- no --> LOCAL["SQLite and local files"]
    API --> AI["Groq API"]
    API --> TEX["Tectonic or pdflatex"]
```

## Tech stack

| Layer | Tools |
| --- | --- |
| Backend | Python 3.12, FastAPI, Uvicorn, httpx, Pydantic |
| Frontend | Vanilla JavaScript, CodeMirror 5, PDF.js, Lucide, Inter (all served locally) |
| Data | Supabase (Postgres, Auth, Storage) or SQLite |
| AI | Groq, `openai/gpt-oss-120b` by default |
| Documents | pypdf, defusedxml, Tectonic or TeX Live |
| Deployment | Docker |

## Getting started

### Prerequisites

- Python 3.12
- [Tectonic](https://tectonic-typesetting.github.io/en-US/install.html) on your `PATH`, or TeX Live with `pdflatex`
- A [Supabase](https://supabase.com) project (required for sign-in)
- A [Groq API key](https://console.groq.com/keys) (optional)

### 1. Install

```bash
git clone https://github.com/AadityaTiwary1/CareerForge.git
cd CareerForge
python -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env
```

### 2. Configure

Edit `.env` with your own project's values.

| Variable | Required | Purpose |
| --- | --- | --- |
| `SUPABASE_URL` | Yes | Your Supabase project URL |
| `SUPABASE_PUBLISHABLE_KEY` | Yes | Used for sign-up and sign-in |
| `SUPABASE_SECRET_KEY` | No | Stores data in Supabase instead of locally |
| `GROQ_API_KEY` | No | Turns on the AI features |
| `GROQ_MODEL` | No | Defaults to `openai/gpt-oss-120b` |
| `CF_DATA_DIR` | No | Local data folder, default `.data` |
| `CF_COMPILER` | No | Full path to `tectonic` or `pdflatex` if not on `PATH` |
| `CF_SAMPLES` | No | Set to `1` to fill a new local library with example data |
| `ALLOWED_HOSTS` | No | Comma-separated hostnames, for hosted deployments |
| `CF_LEGACY_OWNER_EMAIL` | No | Account that receives records created before sign-in existed |

For cloud storage, run [`schema.sql`](schema.sql) once in the Supabase SQL editor before setting `SUPABASE_SECRET_KEY`. It creates the tables, history trigger and two private buckets.

> **Keep the secret keys private.** Never commit `.env` or put these keys in browser code or a Docker image.

### 3. Run

```bash
python documents.py   # first time only: primes the LaTeX cache (needs internet with Tectonic)
python main.py
```

Open <http://127.0.0.1:8000>, create an account, confirm your email and sign in.

### Without a Groq key

Keyword ranking, section ordering and a basic cover letter template still work. Rewriting, Q&A, semantic review and AI error correction need a key.

## Using CareerForge

1. **Upload** a master resume and check the imported text. Scanned PDFs need OCR first.
2. **Create a workspace** from a job description. It keeps a snapshot of the master resume.
3. **Optimize** and review the suggestions before applying them.
4. **Compile** and inspect the PDF, then generate the cover letter.
5. **Track** the application and its deadline.

Shortcuts: `Ctrl+K` search, `Ctrl+S` save, `Ctrl+Enter` compile.

The ATS percentage is keyword coverage from a fixed, English-oriented list. It does not predict any employer's score.

## Docker

```bash
docker build -t careerforge .
docker run --rm --env-file .env -p 127.0.0.1:8000:8000 -v careerforge-data:/data careerforge
```

The image uses TeX Live and runs as a non-root user.

## Moving older local data to Supabase

This applies only to local records created before sign-in was added. With the app stopped, `schema.sql` applied, `SUPABASE_SECRET_KEY` set and an empty cloud library:

```bash
python storage.py --copy-to-supabase
```

Then set `CF_LEGACY_OWNER_EMAIL` to your account's email and sign in to claim the records. Local data is left unchanged.

> Records created while signed in to local storage are not copied by this command.

## Security notes

- Sessions use an `HttpOnly`, `SameSite=Strict` cookie. Provider tokens never reach the browser.
- Requests pass host, origin and custom header checks, and responses set a Content Security Policy.
- By default only localhost and private networks are accepted. Setting `ALLOWED_HOSTS` turns off the client IP check, so use it only behind HTTPS.
- LaTeX compiles in a temporary directory with shell escape disabled, blocked file commands and time limits. This is not a full sandbox, so compile trusted documents only.
- Sessions are held in memory: run a single server process. A restart signs everyone out.
- With Groq enabled, job descriptions, resume text and knowledge base entries may be sent to Groq.

## Tests

```bash
python -m unittest -v
```

Tests use temporary local data and test doubles, so they do not touch your cloud accounts.

## Project structure

```text
main.py          API routes and request checks
auth.py          Supabase email/password sign-in
storage.py       Supabase and SQLite storage, version history
writing.py       Keyword analysis and AI suggestions
projects.py      Detection and removal of project blocks
documents.py     Text extraction and LaTeX compilation
schema.sql       Database tables, policies and buckets
test_app.py      Test suite
static/          Frontend and vendored libraries
```

## Third-party assets

License files for the vendored libraries are in [`static/vendor`](static/vendor). The dashboard illustration ([`static/summit.png`](static/summit.png)) is AI-generated.
