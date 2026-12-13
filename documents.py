"""Resume import, templates, and a separate, resource-limited TeX process."""
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import zipfile
from pathlib import Path


def worker():
    # Assign limits before launching any compiler or giving it the input.
    if sys.platform == "win32":
        import win32api
        import win32job as job
        handle = job.CreateJobObject(None, "cf-" + os.urandom(12).hex())
        info = job.QueryInformationJobObject(handle, job.JobObjectExtendedLimitInformation)
        limits = info["BasicLimitInformation"]
        limits.update(LimitFlags=(job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE |
                                  job.JOB_OBJECT_LIMIT_PROCESS_MEMORY |
                                  job.JOB_OBJECT_LIMIT_ACTIVE_PROCESS |
                                  job.JOB_OBJECT_LIMIT_PROCESS_TIME),
                      PerProcessUserTimeLimit=18 * 10_000_000, ActiveProcessLimit=2)
        info["ProcessMemoryLimit"] = 768 * 1024**2
        job.SetInformationJobObject(handle, job.JobObjectExtendedLimitInformation, info)
        job.AssignProcessToJobObject(handle, win32api.GetCurrentProcess())
    else:
        import resource
        for name, value in [("CPU", 18), ("AS", 768 * 1024**2), ("FSIZE", 16 * 1024**2), ("NOFILE", 96)]:
            resource.setrlimit(getattr(resource, "RLIMIT_" + name), (value, value))
    return subprocess.call(sys.argv[2:], stdin=subprocess.DEVNULL)


if __name__ == "__main__" and "--worker" in sys.argv:
    sys.exit(worker())

from defusedxml import ElementTree
from pypdf import PdfReader
from storage import check

HEADER = r"""\documentclass[11pt]{article}
\usepackage[margin=0.82in]{geometry}
\pagestyle{empty}
\setlength{\parindent}{0pt}
\setlength{\parskip}{5pt}
\begin{document}
"""
END = "\\end{document}\n"
ESCAPES = {**{c: "\\" + c for c in "&%$#_{}"}, "\\": r"\textbackslash{}",
           "~": r"\textasciitilde{}", "^": r"\textasciicircum{}", "<": r"\textless{}", ">": r"\textgreater{}"}


def escape(s):
    return "".join(ESCAPES.get(c, c) for c in s)


def resume_tex(text):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    check(lines, "No text found. Use a searchable PDF, DOCX or UTF-8 TEX file.")
    content = [r"{\LARGE\bfseries " + escape(lines[0]) + r"}\par"]
    for line in lines[1:]:
        if re.fullmatch(r"(?:technical |professional |work |core |relevant )?(experience|skills|education|"
                        r"projects|publications|certifications|awards|summary|profile|achievements|languages|"
                        r"employment|volunteering|interests|qualifications|leadership):?", line, re.I):
            content.append(r"\section*{" + escape(line.rstrip(":").title()) + "}")
        elif re.match(r"^([-*•●▪‣])\s*", line):
            content.append(r"\textbullet\ " + escape(line[1:].strip()) + r"\par")
        else:
            content.append(escape(line) + r"\par")
    return HEADER + "\n".join(content) + "\n" + END


def plain(tex):
    s = tex.split(r"\begin{document}")[-1].split(r"\end{document}")[0]
    s = re.sub(r"(?<!\\)%[^\n]*", "", s)
    s = re.sub(r"\\(?:par|item)\b|\\\\", "\n", s)
    s = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?", "", s)
    s = re.sub(r"\\([&%$#_{} ])", r"\1", s)
    return "\n".join(x.strip() for x in re.sub("[{}]", "", s).splitlines() if x.strip())


def extract(name, blob):
    ext = Path(name).suffix.lower()
    check(ext in (".pdf", ".docx", ".tex"), "Upload a PDF, DOCX or TEX resume.")
    check(0 < len(blob) <= 10 * 1024**2, "Files must be nonempty and at most 10 MB each.")
    try:
        if ext == ".tex":
            tex = blob.decode("utf-8-sig").replace("\r\n", "\n")
            text = plain(tex)
        elif ext == ".pdf":
            check(b"%PDF-" in blob[:1024], "Select a valid PDF file.")
            pdf = PdfReader(io.BytesIO(blob))
            check(not pdf.is_encrypted and len(pdf.pages) <= 30, "Use a PDF with at most 30 pages and no password.")
            text = "\n".join(p.extract_text() or "" for p in pdf.pages)
        else:
            with zipfile.ZipFile(io.BytesIO(blob)) as archive:
                part = archive.getinfo("word/document.xml")
                check(part.file_size <= 12 * 1024**2, "DOCX text is too large.")
                xml = ElementTree.fromstring(archive.read(part))
                text = "\n".join("".join(t.text or "" for t in p.iterfind(".//{*}t"))
                                 for p in xml.iterfind(".//{*}p"))
    except (ValueError, KeyError, OSError, RuntimeError, zipfile.BadZipFile, ElementTree.ParseError):
        check(False, "Could not read the document. Check its format and encoding.")
    except Exception as exc:
        from fastapi import HTTPException
        if isinstance(exc, HTTPException):
            raise
        check(False, "Unable to extract text. Try a different PDF or DOCX.")
    check(text.strip() and "\x00" not in text, "No readable text. Run OCR on scanned documents before uploading.")
    check(len(text) <= 80000, "Limit resumes to 80,000 characters.")
    result = tex if ext == ".tex" else resume_tex(text)
    check(len(result) <= 120000, "The LaTeX document exceeds 120,000 characters.")
    return result


def compiler():
    for candidate in [os.getenv("CF_COMPILER"), shutil.which("tectonic"), os.getenv("CODEX_TECTONIC_PATH"),
                      shutil.which("pdflatex")]:
        if candidate and Path(candidate).is_file():
            p = Path(candidate)
            return str(p.parent.resolve() / p.name)
    return None


# Resume documents are standalone. Do not accept file I/O primitives or external tools.
UNSAFE = re.compile(r"\\(?:input|include|includeonly|includegraphics|openin|openout|closein|closeout|"
                    r"read|readline|write|immediate|special|directlua|catcode|csname|newread|newwrite|"
                    r"pdf[a-z]*(?:file|obj|image|literal|action|stream)|XeTeX(?:picfile|pdffile)|"
                    r"verbatiminput|lstinputlisting|InputIfFileExists|IfFileExists|usemintedstyle|"
                    r"ShellEscape|bibliography|addbibresource|usepackage\s*(?:\[[^\]]*\])?\s*\{[^}]*minted)"
                    r"(?![a-zA-Z])|\^\^|\.\.[/\\]|\b[a-z]:[/\\]", re.I)
gate = threading.BoundedSemaphore(2)

# Common pdfLaTeX resume boilerplate. Match complete lines only, never a
# caller-supplied path. Keep newlines so compiler diagnostics retain line numbers.
GLYPHS = re.compile(r"(?m)^[ \t]*\\input[ \t]*\{glyphtounicode(?:\.tex)?\}[ \t]*(?=%|\r?$)")
UNICODE_FLAG = re.compile(r"(?m)^[ \t]*\\pdfgentounicode[ \t]*=?[ \t]*[01][ \t]*(?=%|\r?$)")


def compile_tex(source, warm=False):
    check(len(source) <= 120000 and source.strip(), "Provide a nonempty, standalone LaTeX document.")
    source = source.replace("\r\n", "\n")
    original = source
    source, glyph_count = GLYPHS.subn("", original)
    code = re.sub(r"(?<!\\)%[^\n]*\n", "", source)
    blocked = UNSAFE.search(code)
    if blocked:
        check(False, f"Blocked {blocked.group()!r}. External files, shell commands and low-level TeX commands are disabled.")
    binary = compiler()
    check(binary and Path(binary).is_file(), "Install Tectonic or TeX Live and restart CareerForge.", 503)
    if "tectonic" in Path(binary).name.lower():
        source = UNICODE_FLAG.sub("", source)
        args = [binary, "-X", "compile", "--untrusted", "--reruns", "1"]
        if not warm:
            args.append("--only-cached")
        args.append("main.tex")
    else:
        check(Path(binary).stem.lower() == "pdflatex", "CF_COMPILER must point to tectonic or pdflatex.")
        if glyph_count:
            # Only the fixed TeX Live resource, after validating all user input.
            source = GLYPHS.sub(lambda _: r"\input{glyphtounicode.tex}", original)
        args = [binary, "-no-shell-escape", "-halt-on-error", "-interaction=nonstopmode", "main.tex"]
    with gate, tempfile.TemporaryDirectory(prefix="cf-") as folder:
        root = Path(folder)
        (root / "main.tex").write_text(source, encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k.upper() in {
            "PATH", "WINDIR", "SYSTEMROOT", "APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOME",
            "XDG_CACHE_HOME", "TECTONIC_CACHE_DIR", "FONTCONFIG_PATH", "LANG"}}
        env.update(TEMP=folder, TMP=folder, TMPDIR=folder, openin_any="p", openout_any="p",
                   shell_escape="f", TEXMFOUTPUT=folder, TEXMFHOME=folder)
        if not warm:
            env["TECTONIC_UNTRUSTED_MODE"] = "1"
        with (root / "build.txt").open("wb") as log:
            proc = subprocess.Popen([sys.executable, "-I", str(Path(__file__).resolve()), "--worker", *args],
                                    cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=log,
                                    stderr=subprocess.STDOUT, start_new_session=os.name != "nt",
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            try:
                proc.wait(timeout=150 if warm else 25)
            except subprocess.TimeoutExpired:
                if os.name == "nt":
                    proc.kill()
                else:
                    import signal
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
                return None, "Compilation timed out. Check for loops or very large content."
        with (root / "build.txt").open("rb") as log:
            log.seek(max(0, (root / "build.txt").stat().st_size - 9000))
            output = log.read().decode("utf-8", "replace").replace(folder, ".")
        pdf = root / "main.pdf"
        if proc.returncode or not pdf.exists():
            return None, output or "The compiler stopped. Check resource limits and local packages."
        check(pdf.stat().st_size <= 15 * 1024**2, "Compiled PDF exceeds 15 MB.")
        return pdf.read_bytes(), output


RESUME_PACKAGE_TEST = r"""\documentclass[letterpaper,10pt]{article}
\usepackage[empty]{fullpage}
\usepackage{titlesec,marvosym}
\usepackage[usenames,dvipsnames]{color}
\usepackage{verbatim,enumitem}
\usepackage[hidelinks]{hyperref}
\usepackage{fancyhdr}
\usepackage[english]{babel}
\usepackage{tabularx,multicol}
\begin{document}
{\Huge \scshape Name}\\
\textbf{Software $|$ Skills}\\
\small \texttt{Link} \textbf{Date} \textit{Title}
\section{\scshape\bfseries Experience}
\begin{itemize}[label={$\bullet$}]
\item \href{https://example.org}{Link}
\end{itemize}
\end{document}"""


if __name__ == "__main__":
    # Prime the offline cache with trusted templates, never uploaded files.
    pdf, log = compile_tex(resume_tex("Alex Morgan\nalex@example.com\nExperience\n"
                                     "• Built accessible tools & improved usage by 10%.\n"
                                     "Skills\nPython, SQL, C#\nEducation\nBSc"), warm=True)
    print(log)
    if pdf and "tectonic" in Path(compiler()).name.lower():
        pdf, log = compile_tex(RESUME_PACKAGE_TEST, warm=True)
        print(log)
    sys.exit(0 if pdf else 1)



