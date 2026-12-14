"""Identify complete, independently removable project blocks in standalone resumes."""
import re

from documents import plain
from storage import check

SECTION = re.compile(r"^\s*\\section\*?\{([^{}]+)\}")
PROJECTS = re.compile(r"(?:(?:selected|personal|academic|technical|key|featured|relevant|software) )*projects?(?: experience)?", re.I)


def balanced(lines):
    depth, stack = 0, []
    for line in lines:
        for token in re.finditer(r"\\(begin|end)\{([^{}]+)\}|(?<!\\)[{}]", line):
            if token[1] == "begin":
                stack.append(token[2])
            elif token[1] == "end":
                if not stack or stack.pop() != token[2]:
                    return False
            else:
                depth += 1 if token[0] == "{" else -1
                if depth < 0:
                    return False
    return not depth and not stack


def blocks(source):
    """Return one-based inclusive line ranges. Never let a model choose source offsets."""
    lines = [re.split(r"(?<!\\)%", s)[0].strip() for s in source.splitlines()]
    projects = []
    active = False
    for i, line in enumerate(lines):
        section = SECTION.match(line)
        if section:
            active = bool(PROJECTS.fullmatch(section[1].strip()))
            continue
        if not active or not line:
            continue
        if r"\end{document}" in line:
            break
        if re.match(r"\\resumeProjectHeading\b", line):
            end = i + 1
            while end < len(lines) and not re.match(
                    r"\\(?:resumeProjectHeading|resumeSubHeadingListEnd|resumeItemListEnd|section|end\{document\})", lines[end]):
                end += 1
            if end == len(lines) or lines[end] != r"\resumeItemListEnd":
                continue
            if sum(s == r"\resumeItemListStart" for s in lines[i:end]) != 1:
                continue
            title = re.search(r"\\textbf\{([^{}]+)\}", " ".join(lines[i:end]).split(r"\resumeItemListStart")[0])
            if not title:
                continue
            name = title[1]
        elif re.match(r"\\(?:subsection\*?|textbf)\{", line):
            start = i + 1
            while start < len(lines) and not lines[start]:
                start += 1
            if start == len(lines) or not re.fullmatch(r"\\begin\{itemize\}(?:\[[^\]]*\])?", lines[start]):
                continue
            end = next((j for j in range(start+1,len(lines)) if lines[j] == r"\end{itemize}"), None)
            if end is None or any(SECTION.match(s) for s in lines[i:end]):
                continue
            name = plain(line)
        elif line.endswith(r"\par") and not line.startswith("\\") and i+1 < len(lines) and lines[i+1].startswith(r"\textbullet"):
            name = plain(line)
            end = i + 1
            while end+1 < len(lines) and lines[end+1].startswith(r"\textbullet"):
                end += 1
        else:
            continue
        if (not name or (projects and projects[-1]["end"] >= i+1)
                or not balanced(lines[i:end+1]) or any(r"\end{document}" in s for s in lines[i:end+1])):
            continue
        projects.append(dict(id=i+1, end=end+1, title=plain(name)[:140]))
    return projects


def remove(source, selected):
    projects = blocks(source)
    ids = {p["id"] for p in projects}
    check(selected and set(selected) <= ids, "Select a current project to remove.", 422)
    check(set(selected) != ids, "Keep at least one project in the section.", 422)
    lines = source.splitlines(keepends=True)
    changes = []
    for p in projects:
        if p["id"] in selected:
            span = slice(p["id"]-1, p["end"])
            changes.append(dict(line=p["id"], title=p["title"], before="".join(lines[span]), after=""))
            lines[span] = [""] * (p["end"] - p["id"] + 1)
    return "".join(lines), changes


def retained_master(master, draft):
    """Keep removed project blocks out of subsequent resume prompts."""
    if master == draft:
        return master
    originals = blocks(master)
    titles = {p["title"] for p in blocks(draft)}
    omitted = [p["id"] for p in originals if p["title"] not in titles]
    if not omitted or len(omitted) == len(originals):
        return master
    return remove(master, omitted)[0]
