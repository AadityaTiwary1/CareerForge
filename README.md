# CareerForge AI

A job search workspace with separate libraries for verified Supabase users. FastAPI serves the dashboard, API, CodeMirror 5 editor, PDF.js preview, icons and font. No frontend build or external browser scripts are needed.

## Run locally on Windows

Use Python 3.12 and [Tectonic](https://tectonic-typesetting.github.io/en-US/install.html) on PATH. TeX Live with pdflatex also works. In PowerShell from the project folder run

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python.exe documents.py
.\.venv\Scripts\python.exe main.py
~~~

Open [CareerForge](http://127.0.0.1:8000). Press Ctrl+C in the server terminal to stop it. For later launches only the last command is needed. If the compiler is outside PATH, set `CF_COMPILER` in the local .env to the full executable path, preferably using forward slashes.

The trusted `documents.py` template primes Tectonic’s cache and requires internet access the first time. Run it under the same account as the server. Uploaded documents compile offline. For missing packages, precompile a trusted example with those packages locally or install them with TeX Live. Use standalone documents. External files, custom classes that are unavailable locally, external graphics and some low-level TeX commands are unsupported.

## Connect Supabase and Groq

Enable email and password sign-in and email confirmation in Supabase Auth. Set the project's Site URL to the app address. The server needs `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` for authentication even with SQLite. Register, confirm your email and sign in. A server restart ends active sessions.

Pre-login cloud records stay private until the server operator sets `CF_LEGACY_OWNER_EMAIL` to the intended owner's verified login address. That account receives the unassigned library on its next dashboard load. Remove this setting after verifying the import.

The public URL and publishable key are in .env.example. The backend uses the privileged key. **Revoke previously exposed credentials** in the [Supabase API key settings](https://supabase.com/dashboard/project/vrwkpuvzanqsnktsbeii/settings/api-keys) and [Groq key console](https://console.groq.com/keys). Check dependent apps before retiring a shared key. See [Supabase key types and rotation](https://supabase.com/docs/guides/getting-started/api-keys). Keep replacements out of chat, source control, browser code and Docker layers.

1. Stop the app. Run [schema.sql](schema.sql) in the project's [SQL editor](https://supabase.com/dashboard/project/vrwkpuvzanqsnktsbeii/sql/new). It creates the records, version trigger, private index view, migration function and two [private buckets](https://supabase.com/docs/guides/storage/buckets/fundamentals), `cf-originals` and `cf-pdfs`. Use PostgreSQL 15 or later and enable the project's Data API for the public schema. Keep the tables and buckets private. Review any pre-existing permissive storage policies in a shared project.
2. In the ignored .env file set `SUPABASE_SECRET_KEY` and `GROQ_API_KEY` to newly rotated values. Leave `GROQ_MODEL=openai/gpt-oss-120b`. Both services work independently. Changes take effect on server restart.
3. If you have personal local data, export a ZIP before switching. To copy it to a **fresh, empty** cloud library run `.\.venv\Scripts\python.exe storage.py --copy-to-supabase` before the first cloud launch. It skips sample records and copies files, versions, settings and current documents. It leaves the local data intact. There is no continuous sync or merge. If copying is interrupted, check for partially uploaded files before retrying.
4. Run `.\.venv\Scripts\python.exe main.py`. Open Settings, verify the storage label, upload a test master, save a revision and compile a PDF. Confirm the file appears in the private bucket. Test an AI review using non-sensitive example content.

With no Supabase secret the server uses persistent SQLite and files under `.data`. To override that directory set `CF_DATA_DIR`. A new local library shows labeled examples, including illustrative scores and charts. The first personal upload or **Settings → Hide sample data** hides these records. Set `CF_SAMPLES=0` for a fresh empty library. Existing local data remains on disk after switching to cloud. A configured cloud failure returns an error and does not silently switch storage.

With no Groq key the service uses keyword ranking, section ordering and a basic cover-letter template. Rewriting, Q&A, semantic review and AI error correction require Groq. With a key, job detection can send the first 1,800 characters of a job description to Groq. Writing requests can include the job, selected master, verified entries, editing request, current draft and compilation log. Responses use [Groq JSON mode](https://console.groq.com/docs/structured-outputs) and [GPT-OSS](https://console.groq.com/docs/model/openai/gpt-oss-120b). Identical requests reuse a bounded, in-memory cache. Oversized writing requests retry with a smaller selection of relevant text. Short rate limits retry up to three times using the Retry-After value, with a cumulative delay budget of about 75 seconds per request. Longer limits report the wait time. Provider quotas and pricing apply.

## Workflow

**Add missing keywords** on the ATS tab and **Optimize resume** both send the full missing list to Groq. The server checks the resulting LaTeX, preserves existing keyword matches and can request one more pass for gaps. The review shows remaining terms. Check the proposed career objectives before accepting. They count toward exact text coverage and are labeled separately because they describe future goals. Unsupported qualifications can remain missing.

- Upload one or more PDF, DOCX or UTF-8 TEX files, up to 10 MB each. Import preserves TEX and converts extracted PDF or DOCX text into editable LaTeX. Scanned PDFs need OCR first. Multi-column or unusual files may need manual cleanup. Check your contact details, headings and dates before tailoring.
- In Master resumes use the options menu to set a default, duplicate, rename or delete. Open a master to edit it, compile, download the original, or restore a revision.
- Choose **New workspace**, paste a job description and confirm the detected company and role. The name combines company, role and creation date. Each workspace keeps a fixed snapshot of the selected master revision. Changes or deletion of the master leave that snapshot in place. Create another workspace to start from a different master.
- Optimize the resume and review suggestions before applying them. Optimization and assistant edits target numbered text fields in the current LaTeX. The server applies the edits inside the original template, preserving the preamble, links, custom commands and unchanged lines. Only the master snapshot and verified knowledge supply applicant evidence. Unusual nested macros and multiline fields can be skipped. Cover letters use paragraphs generated by Groq inside a local LaTeX template. Numerical and recognized skill checks help catch unsupported additions. They cannot prove every claim. Verify all results before sending. An AI correction or rewrite is applied only after review.
- Compile and inspect the PDF. Generate the letter on its own tab, edit and compile it separately. The download menu provides TEX and current PDFs. Compilation logs are in Preview. Autosave runs after edits. A conflicting edit from another window is rejected. Copy unsaved changes before refreshing. Prior sources remain in version history. Recompile to recreate an older PDF.
- ATS analysis shows estimated coverage of a deterministic, English-oriented keyword list. Exact matches earn one point. An AI-proposed related match with a quote present in the evaluated document earns half a point. The percentage is points divided by the number of terms. The tool does not predict an employer’s actual score. A manual resume or job description change resets semantic evidence until the next review.
- Edit deadlines, status, notes and the job description under Job details and click **Save details**. Use the tracker to filter, search or drag jobs between stages. On touch screens use the status control. Search the library with Ctrl+K, save LaTeX with Ctrl+S and compile with Ctrl+Enter.
- Export from Settings. The ZIP contains library.json, original uploads, available PDFs and versioned TEX files, including any hidden sample records. Keep the archive private. For a complete local restore, also copy the entire .data directory while the app is stopped. For cloud recovery, back up both database and storage objects. Deleting a record removes its files and versions. Workspace snapshots may retain information copied from a deleted master.

## Docker

The supplied image runs as an unprivileged user and uses TeX Live. Use a current Docker version and [publish only to loopback](https://docs.docker.com/engine/network/port-publishing/). Pass keys at runtime. Leave Windows-specific `CF_COMPILER` or `CF_DATA_DIR` overrides out of the container environment.

~~~powershell
docker build -t careerforge .
docker run --rm --name careerforge --env-file .env -p 127.0.0.1:8000:8000 -v careerforge-data:/data --memory=1536m --cpus=2 --pids-limit=80 --cap-drop=ALL --security-opt=no-new-privileges careerforge
~~~

## Privacy and phone access

The backend verifies Supabase sessions and scopes records, files and suggestions to the account. Users share the server's Groq quota and compiler resources. The Windows launcher binds to loopback. Run one server process because sessions and pending suggestions are held in memory.

For a phone on a trusted private network or VPN, bind only to the computer's private adapter IP, for example `.\.venv\Scripts\python.exe -m uvicorn main:app --host 192.168.1.20 --port 8000 --no-proxy-headers`. Substitute your own address. Restrict the firewall to trusted clients and open `http://192.168.1.20:8000` on the phone. Use an encrypted VPN for sensitive data. Ordinary LAN HTTP has no transport encryption.

Compilation uses a fresh temporary directory, a reduced environment, no shell escape, offline Tectonic untrusted mode or restricted pdflatex, a wall timeout, CPU and memory limits, and a PDF size cap. Windows uses Job Objects. Linux also limits output file size and open descriptors. These restrictions are defense in depth. Use trusted documents and an isolated container for stronger separation. This app is unsuitable for public, multi-user or hostile file processing.

## Tests and dependencies

Run `.\.venv\Scripts\python.exe -m unittest -v` after priming Tectonic. Tests use temporary local data, test doubles for outbound services and a real compiler when installed. They do not use your cloud accounts.

The frontend dependencies and license files are in static/vendor. CodeMirror 5.65.20 with stex, PDF.js 5.4.624, Lucide 0.468.0 and Inter variable via Fontsource 5.2.6 are served directly by FastAPI.


<details>
<summary>Dashboard illustration credits and generation prompt</summary>

[static/summit.png](static/summit.png) was created with the built-in image generator using this prompt.

> Use case: illustration-story. An ultra-wide panoramic 3:1 horizontal editorial vignette illustration asset, fine pen and watercolor travel journal, for the right half of a clean white dashboard header. On pure bright white paper with absolutely NO border, no lettering. A small triangular vivid vermilion orange flag on a thin pole planted on the highest summit of a rugged alpine mountain, a clean winding thin dashed ink path snaking from the left foothills up the ridge to the flag. The distinct rocky mountain peak with flag is at 65 percent of the width. Delicate highly detailed etched ink hatching on the slopes, snow-white negative shapes on the rock, muted washes of desaturated powder blue, cool slate and navy ink on shadows. Layered faded lighter blue distant mountain silhouettes extend left and right. Large perfectly round flat tangerine orange sun rising behind a left distant lower ridge, a few tiny black birds and wispy faint cloud line strokes. Tiny pine trees in foreground on right. DESIGNER, minimalist, airy and adventurous. Wide and low. The entire vignette fades to pure #FFFFFF white on ALL FOUR EDGES in watercolor mist and broken dry ink strokes at bottom and on the sides. Keep the entire flag well inside frame and the top 10% empty white. No people. No background sky color, no beige, no text, no typography, no logo, no UI.

</details>
