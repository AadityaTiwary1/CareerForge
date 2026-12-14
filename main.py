import io
import ipaddress
import json
import mimetypes
import os
import re
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field

import documents as docs
import auth
import writing
from storage import ROOT, Store, account, email, CONFLICT, attachments, check, lock, uid

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(auth.router)
mimetypes.add_type("application/javascript", ".mjs")
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
db = Store()
STAGES = ["Draft", "Applied", "Assessment", "Interview", "Offer", "Rejected"]
DOC = Literal["resume", "letter"]
TYPES = ["Project", "Skill", "Achievement", "Certification", "Publication"]
NETWORKS = [ipaddress.ip_network(n) for n in (
    "127.0.0.0/8", "::1/128", "10.0.0.0/8", "192.168.0.0/16", "172.16.0.0/12", "fc00::/7", "100.64.0.0/10")]
EXTRA_HOSTS = {h.strip().lower() for h in os.getenv("ALLOWED_HOSTS", "").split(",") if h.strip()}


def allowed(host):
    if host == "localhost" or (host and host.lower() in EXTRA_HOSTS):
        return True
    try:
        ip = ipaddress.ip_address(host)
        ip = getattr(ip, "ipv4_mapped", None) or ip
        return any(ip in net for net in NETWORKS)
    except ValueError:
        return False


@app.middleware("http")
async def private(request: Request, call_next):
    origin = request.headers.get("origin")
    host = request.headers.get("host", "")
    scheme = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip() if EXTRA_HOSTS else request.url.scheme
    try:
        client_ok = bool(EXTRA_HOSTS) or (request.client and allowed(request.client.host))
        ok = (client_ok and allowed(urlsplit("//" + host).hostname)
              and (not origin or origin == f"{scheme}://{host}")
              and (request.url.path == "/" and request.method in ("GET", "HEAD")
                   or request.headers.get("sec-fetch-site") not in ("cross-site", "same-site"))
              and (request.method in ("GET", "HEAD") or request.headers.get("x-careerforge") == "1"))
    except ValueError:
        ok = False
    if not ok:
        return JSONResponse({"detail": "Use localhost or a private network and open the app directly."}, 403)
    if int(request.headers.get("content-length", 0)) > 11 * 1024**2:
        return JSONResponse({"detail": "Maximum upload is 10 MB."}, 413)
    public = request.url.path in {"/", "/api/auth/login", "/api/auth/signup", "/api/auth/logout"} or request.url.path.startswith("/static/")
    if public:
        response = await call_next(request)
    else:
        try:
            user_id, address = await run_in_threadpool(auth.authenticate, request)
        except HTTPException as exc:
            return JSONResponse({"detail":exc.detail}, exc.status_code, headers={"Cache-Control":"no-store"})
        user_token, email_token = account.set(user_id), email.set(address)
        try:
            response = await call_next(request)
        finally:
            email.reset(email_token)
            account.reset(user_token)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = ("default-src 'self'; frame-ancestors 'none'; object-src 'none'; "
        "base-uri 'none'; form-action 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
        "font-src 'self' data: blob:; worker-src 'self' blob:; script-src 'self' 'wasm-unsafe-eval'")
    if not request.url.path.startswith("/static"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/")
def index():
    return FileResponse(ROOT / "static/index.html")


def job_data(master, company, role, jd, day, deadline=""):
    data = dict(company=company, role=role, jd=jd, day=day, status="Draft", deadline=deadline, notes="",
                masterId=master["id"], masterName=master["data"]["name"], masterRev=master["rev"],
                base=master["data"]["resume"], resume=master["data"]["resume"], letter="", pinned=False)
    data["analysis"] = writing.analyze(data, data["resume"])
    return data


def samples():
    # Only in a new local library, removable independently from personal records.
    t = datetime.now(timezone.utc)
    masters = []
    for i, (name, skills) in enumerate([
        ("Product Designer", "Figma, prototyping, interaction design, user research, UX, UI, accessibility, design systems, collaboration, analytics, HTML, CSS"),
        ("UX Researcher", "User research, Figma, prototyping, UX, analytics, A/B testing, communication"),
        ("Design Engineer", "React, TypeScript, CSS, JavaScript, HTML, Figma, Git, design systems, accessibility")]):
        text = ("Alex Morgan\nalex@example.com\n" + name + "\nExperience\nNorthwind Studio | 2022 to present\n"
                "• Designed the checkout and account flows for a subscription storefront.\n"
                "• Worked with engineers to document reusable components and improve keyboard navigation.\n"
                "Projects\n• Tested new onboarding flows with first-time customers.\nSkills\n" + skills +
                "\nEducation\nBA, Design")
        masters.append(db.create("master", dict(name=name, resume=docs.resume_tex(text), sample=True),
                                 stamp=(t - timedelta(days=i * 3 + 1)).isoformat()))
    jobs = [
        ("Linear", "Senior Product Designer", 3, 2, 88), ("Stripe", "Product Designer", 1, 0, 92),
        ("Figma", "Design Engineer", 2, 4, 78), ("Notion", "Product Designer", 0, 6, 0),
        ("Google", "UX Designer", 1, 0, 85), ("Spotify", "UX Researcher", 3, 0, 86),
        ("Airbnb", "Product Designer", 4, 0, 94), ("Vercel", "Design Engineer", 1, 0, 80),
        ("Dropbox", "UX Designer", 1, 0, 87), ("Apple", "Product Designer", 5, 0, 72),
        ("Slack", "UX Designer", 3, 0, 87), ("Webflow", "Design Engineer", 1, 0, 83),
        ("Canva", "Product Designer", 2, 0, 78), ("Arc", "Product Designer", 5, 0, 81),
        ("Asana", "Product Designer", 1, 0, 89), ("Wise", "UX Designer", 1, 0, 90),
        ("Raycast", "Product Designer", 0, 0, 0), ("Coda", "UX Designer", 1, 0, 80)]
    for i, (company, role, stage, days, score) in enumerate(jobs):
        master = masters[2 if role == "Design Engineer" else 1 if "Research" in role else 0]
        jd = f"{role} at {company}\n" + ("React, JavaScript, HTML, CSS, Git, design systems, TypeScript, Figma, SQL." if master == masters[2]
                else "Figma, user research, prototyping, design systems, UI, UX, accessibility, analytics, communication.")
        data = job_data(master, company, role, jd, (t.date() - timedelta(days=i * 2)).isoformat(),
                        (t.date() + timedelta(days=days)).isoformat() if days else "")
        data.update(sample=True, status=STAGES[stage], pinned=i in (0, 1, 2))
        data["analysis"]["after"]["score"] = score or None
        db.create("job", data, stamp=(t - timedelta(minutes=[12, 100, 240, 1440, 2880][i] if i < 5 else 1440*i)).isoformat())
    return {"name": "Alex Morgan", "theme": "light", "default": masters[0]["id"], "samples": True}


def settings():
    with lock:
        current = db.rows(kind="settings")
        if current:
            return current[0]
        data = dict(name="", theme="light", default="", samples=False)
        if not db.cloud and os.getenv("CF_SAMPLES", "0") == "1" and not db.rows():
            data = samples()
        return db.create("settings", data)


def summary(row):
    d = row["data"]
    fields = ("name", "company", "role", "day", "status", "deadline", "pinned", "notes",
              "category", "text", "sample", "masterName", "filename")
    return {**row, "data": {**{k: d[k] for k in fields if k in d},
                             "score": d.get("score", d.get("analysis", {}).get("after", {}).get("score"))}}


@app.get("/api/state")
def state():
    db.link_legacy()
    prefs = settings()
    rows = db.rows(summary=True)
    return dict(settings=prefs, email=email.get(), stages=STAGES, categories=TYPES, cloud=db.cloud, ai=bool(writing.KEY),
                compiler=bool(docs.compiler()), model=writing.MODEL,
                items=[summary(r) for r in rows if r["kind"] != "settings" and
                       (not r["data"].get("sample") or prefs["data"].get("samples"))])


class Job(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    master: UUID
    jd: str = Field(min_length=5, max_length=32000)
    company: str = Field(min_length=1, max_length=100)
    role: str = Field(min_length=1, max_length=120)
    day: date
    deadline: date | None = None


@app.post("/api/identify")
def identify(body: dict):
    jd = body.get("jd")
    check(isinstance(jd, str) and 5 <= len(jd) <= 32000, "Paste a job description.")
    return writing.identify(jd)


@app.post("/api/jobs")
def new_job(job: Job):
    master = db.get(str(job.master), "master")
    return db.create("job", job_data(master, job.company, job.role, job.jd, job.day.isoformat(),
                                     job.deadline.isoformat() if job.deadline else ""))


@app.post("/api/upload")
def upload(file: UploadFile = File(...)):
    name = (file.filename or "").replace("\\", "/").split("/")[-1]
    blob = file.file.read(10485761)
    tex = docs.extract(name, blob)
    with lock:
        prefs = settings()
        item = uid()
        ext = Path(name).suffix.lower()
        path = "cf-originals/" + item + ext
        db.put(path, blob, mimetypes.guess_type(name)[0] or "application/octet-stream")
        try:
            row = db.create("master", dict(name=Path(name).stem[:120], resume=tex, original=path, filename=name), item)
        except Exception:
            db.remove_file(path)
            raise
        p = prefs["data"]
        if not p.get("default") or p.get("samples"):
            default_name = p.get("samples") and p["name"] == "Alex Morgan"
            db.save(prefs, {**p, "samples": False, "default": item, "name": "" if default_name else p["name"]})
        return row


def validate_fact(data):
    check(data.get("category") in TYPES and data.get("text", "").strip() and data.get("name", "").strip(),
          "Add a title, category and verified details.")


@app.post("/api/facts")
def new_fact(body: dict):
    data = {k: str(body.get(k, "")).strip() for k in ("name", "category", "text")}
    validate_fact(data)
    check(len(data["name"]) <= 120 and len(data["text"]) <= 4000, "Please shorten this entry.")
    return db.create("fact", data)


@app.get("/api/items/{item}")
def get(item: UUID):
    return db.get(str(item))


def current(item, rev):
    row = get(item)
    check(row["rev"] == rev, CONFLICT, 409)
    return row


@app.post("/api/items/{item}/copy")
def duplicate(item: UUID):
    row = db.get(str(item), "master")
    return db.create("master", {"name": row["data"]["name"][:113] + " copy", "resume": row["data"]["resume"]})


EDITABLE = {"master": {"name", "resume"}, "job": {"company", "role", "jd", "notes", "deadline", "status",
            "pinned", "resume", "letter"}, "fact": {"name", "category", "text"},
            "settings": {"name", "default", "theme", "samples"}}


def update(row, changes, analysis=None):
    d = {**row["data"], **changes}
    check(changes.keys() <= EDITABLE[row["kind"]], "This field is read-only.")
    for k, v in changes.items():
        if k in ("samples", "pinned"):
            check(isinstance(v, bool), "Expected a boolean.")
            continue
        limit = {"resume": 120000, "letter": 120000, "jd": 32000, "notes": 16000, "text": 4000, "company": 100}.get(k, 120)
        check(isinstance(v, str) and "\x00" not in v and len(v) <= limit, f"Invalid {k}. Limit is {limit} characters.")
        if k in ("company", "role", "jd", "resume", "name") and row["kind"] != "settings":
            check(v.strip(), f"Enter a value for {k}.")
    if row["kind"] == "fact":
        validate_fact(d)
    if row["kind"] == "settings":
        check(d["theme"] in ("light", "dark"), "Choose light or dark mode.")
        if changes.get("default"):
            db.get(str(UUID(changes["default"])), "master")
        if changes.get("samples") is False and row["data"].get("samples"):
            d.update(name=changes.get("name", ""), default="")
    if row["kind"] == "job":
        check(d["status"] in STAGES, "Choose an application stage.")
        if d["deadline"]:
            date.fromisoformat(d["deadline"])
        if analysis or changes.keys() & {"resume", "jd"} or d["company"] != row["data"]["company"]:
            d["analysis"] = analysis or writing.analyze(d, d["resume"])
    for doc in ("resume", "letter"):
        if doc in changes and d[doc] != row["data"].get(doc) and doc in d.get("builds", {}):
            d["builds"] = {**d["builds"], doc: {**d["builds"][doc], "stale": True}}
    return db.save(row, d)


@app.patch("/api/items/{item}")
def patch(item: UUID, rev: int, changes: dict):
    with lock:
        try:
            return update(current(item, rev), changes)
        except ValueError:
            raise HTTPException(400, "Invalid date or identifier.")


@app.delete("/api/items/{item}")
def delete(item: UUID, rev: int):
    with lock:
        row = current(item, rev)
        check(row["kind"] != "settings", "Settings cannot be removed.")
        prefs = settings()
        if prefs["data"].get("default") == str(item):
            db.save(prefs, {**prefs["data"], "default": ""})
        db.delete(row)
        writing.completion.cache_clear()
    return {"deleted": True}



def document(row, doc):
    check(row["kind"] == "job" or (row["kind"] == "master" and doc == "resume"), "Unknown document.", 404)
    return row["data"].get(doc, "")


@app.get("/api/items/{item}/{doc}/history")
def history(item: UUID, doc: DOC):
    document(get(item), doc)
    return db.history(str(item), doc)


@app.post("/api/items/{item}/{doc}/compile")
def compile_document(item: UUID, doc: DOC, rev: int):
    row = current(item, rev)
    source = document(row, doc)
    pdf, log = docs.compile_tex(source)
    with lock:
        row = current(item, rev)
        builds = row["data"].get("builds", {})
        old_path = builds.get(doc, {}).get("path")
        path = f"cf-pdfs/{item}/{doc}-{uid()}.pdf" if pdf else None
        if pdf:
            db.put(path, pdf, "application/pdf")
        build = {"ok": bool(pdf), "log": log, "path": path}
        try:
            saved = db.save(row, {**row["data"], "builds": {**builds, doc: build}})
        except Exception:
            if path:
                db.remove_file(path)
            raise
        if old_path:
            db.remove_file(old_path)
        return saved


@app.get("/api/items/{item}/file/{name}")
def download(item: UUID, name: Literal["original", "resume.pdf", "resume.tex", "letter.pdf", "letter.tex"]):
    row = get(item)
    d = row["data"]
    if name == "original":
        check(d.get("original"), "No original file.", 404)
        payload, filename, mime = db.read(d["original"]), d["filename"], "application/octet-stream"
    else:
        doc, ext = name.split(".")
        text = document(row, doc)
        check(text, "Empty document.", 404)
        filename = (d.get("name") or d.get("company") + "-" + d["role"]) + "-" + name
        if ext == "tex":
            payload, mime = text.encode(), "application/x-tex"
        else:
            build = d.get("builds", {}).get(doc, {})
            check(build.get("ok") and not build.get("stale"), "Recompile to download this version.", 409)
            payload, mime = db.read(build["path"]), "application/pdf"
    from urllib.parse import quote
    return Response(payload, media_type=mime, headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename, safe="")})


class Prompt(BaseModel):
    action: Literal["analyze", "optimize", "letter", "rewrite", "ask", "fix", "projects", "prune"]
    request: str = Field(default="", max_length=3000)
    project_ids: list[int] = Field(default_factory=list, max_length=100)


proposals = {}


@app.post("/api/items/{item}/{doc}/assist")
def assist(item: UUID, doc: DOC, rev: int, prompt: Prompt):
    row = current(item, rev)
    document(row, doc)
    check(row["kind"] == "job" or prompt.action == "fix", "Create a workspace for tailoring.")
    check(prompt.action not in ("analyze", "optimize", "letter", "projects", "prune") or
          doc == ("letter" if prompt.action == "letter" else "resume"), "Select the correct document.")
    facts = [x["data"]["name"] + ": " + x["data"]["text"] for x in db.rows(kind="fact")] if writing.KEY else []
    result = writing.suggest(row["data"], prompt.action, doc, prompt.request, facts, project_ids=prompt.project_ids)
    with lock:
        row = current(item, rev)
        if prompt.action == "analyze":
            result["row"] = update(row, {}, result["analysis"])
        elif result.get("tex"):
            token = uid()
            proposals[(account.get(),token)] = (str(item), rev, doc, result.copy())
            if len(proposals) > 32:
                proposals.pop(next(iter(proposals)))
            result["token"] = token
    return result


@app.post("/api/items/{item}/accept/{token}")
def accept(item: UUID, token: UUID):
    with lock:
        proposal = proposals.get((account.get(),str(token)))
        check(proposal and proposal[0] == str(item), "This suggestion expired. Generate it again.", 409)
        _, rev, doc, result = proposal
        row = update(current(item, rev), {doc: result["tex"]}, result.get("analysis"))
        del proposals[account.get(),str(token)]
        return row


@app.get("/api/backup")
def backup():
    output = io.BytesIO()
    with lock, zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        rows = db.rows()
        archive.writestr("library.json", json.dumps(rows, indent=2, ensure_ascii=False))
        for row in rows:
            for path in attachments(row):
                archive.writestr(path, db.read(path))
            for doc in ("resume", "letter"):
                if doc in row["data"]:
                    prefix = row["id"] + "/" + doc
                    archive.writestr(prefix + ".tex", row["data"][doc])
                    for version in db.history(row["id"], doc):
                        archive.writestr(prefix + "-" + str(version["rev"]) + ".tex", version["source"])
    return Response(output.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="CareerForge-backup.zip"'})


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000, proxy_headers=False)

