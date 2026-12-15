"""Keeps the Docmost wiki in step with the Markdown documents of this repository.

Every `.md` at the repository root and `backend/README.md` becomes one page. The tree of pages, and the text of the
section pages, are in `$DOCMOST_DIR/tree.json` (default `/srv/docmost`). A document that the tree does not place goes
under the inbox page, so no document is left out. A page whose source did not change since the last run is not sent.

A page whose document left the repository goes to Docmost's trash. Links between documents become links to their pages. Images and files the documents point to are uploaded to the page
that uses them. Other files of the repository link to GitHub. A local link that resolves to nothing is left as its text.

    ./run.sh python ../scripts/docmost_sync.py          from backend, as the systemd timer runs it
    ./run.sh python ../scripts/docmost_sync.py --dry    prints what would change and sends nothing
"""
import argparse
import hashlib
import json
import mimetypes
import os
import re
import subprocess
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote

import httpx

REPO = Path(__file__).resolve().parent.parent
HOME = Path(os.environ.get("DOCMOST_DIR", "/srv/docmost"))
API = os.environ.get("DOCMOST_API", "http://127.0.0.1:3100/api")
GITHUB = "https://github.com/vaynel/stockpilot/blob/main/"
FILES = {".png", ".svg", ".jpg", ".jpeg", ".gif", ".webp", ".pdf"}
LINK = re.compile(r"(!?)\[((?:[^\[\]]|\[[^\]]*\])*)\]\((<[^>]+>|[^)\s]+)(\s+\"[^\"]*\")?\)")
DIGITS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


def position(n: int) -> str:
    """A sort key Docmost accepts (5 to 12 characters). Keys of one tree sort as their numbers do."""
    return "c" + DIGITS[n // 3844] + DIGITS[n // 62 % 62] + DIGITS[n % 62] + "V"


def split_title(text: str, fallback: str) -> tuple[str, str]:
    """The first `# ` heading is the page title. The rest is the body, as Docmost shows the title above it."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("# "):
            return line[2:].strip(), "\n".join(lines[:i] + lines[i + 1:]).strip() + "\n"
        if line.strip():
            break
    return fallback, text


class Docmost:
    def __init__(self):
        self.http = httpx.Client(base_url=API, timeout=60)
        password = (HOME / "admin.password").read_text().strip()
        answer = self.http.post("/auth/login", json={"email": "admin@stockpilot.lan", "password": password})
        answer.raise_for_status()
        token = answer.cookies.get("authToken") or re.search(r"authToken=([^;]+)", answer.headers.get("set-cookie", "")).group(1)
        self.http.headers["Cookie"] = "authToken=" + token

    def post(self, path: str, body: dict) -> dict:
        answer = self.http.post(path, json=body)
        if answer.status_code >= 400:
            raise RuntimeError(f"{path} {answer.status_code} {answer.text[:300]}")
        return answer.json().get("data", {}) if answer.content else {}

    def upload(self, page_id: str, path: Path) -> str:
        kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        answer = self.http.post("/files/upload", data={"pageId": page_id}, files={"file": (path.name, path.read_bytes(), kind)})
        if answer.status_code >= 400:
            raise RuntimeError(f"upload {path.name} {answer.status_code} {answer.text[:300]}")
        data = answer.json().get("data", answer.json())
        return f"/api/files/{data['id']}/{quote(data['fileName'])}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry", action="store_true")
    dry = parser.parse_args().dry
    tree = json.loads((HOME / "tree.json").read_text())
    state_file = HOME / "state.json"
    state = json.loads(state_file.read_text()) if state_file.exists() else {"space_id": None, "pages": {}, "files": {}}
    tracked = set(subprocess.run(["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True, check=True).stdout.splitlines())

    # The documents: what the patterns find, in the order of the tree, then the ones the tree does not place.
    found = sorted({str(p.relative_to(REPO)) for pattern in tree["include"] for p in REPO.glob(pattern) if p.is_file()})
    pages: list[dict] = []  # key, parent key, source file or text, in tree order

    def place(items: list[dict], parent: str | None, path: str) -> None:
        for item in items:
            if "file" in item:
                pages.append({"key": item["file"], "parent": parent, "file": item["file"]})
            else:
                key = "section:" + path + item["title"]
                pages.append({"key": key, "parent": parent, "text": item["text"], "title": item["title"]})
                place(item.get("children", []), key, path + item["title"] + "/")

    pages.append({"key": "section:home", "parent": None, "text": tree["home"]["text"], "title": tree["home"]["title"]})
    place(tree["sections"], None, "")
    placed = {p["file"] for p in pages if "file" in p}
    loose = [f for f in found if f not in placed]
    if loose:
        pages.append({"key": "section:inbox", "parent": None, "text": tree["inbox"]["text"], "title": tree["inbox"]["title"]})
        pages += [{"key": f, "parent": "section:inbox", "file": f} for f in loose]
    gone = [p["file"] for p in pages if "file" in p and not (REPO / p["file"]).is_file()]
    pages = [p for p in pages if "file" not in p or (REPO / p["file"]).is_file()]
    for p in pages:
        raw = (REPO / p["file"]).read_text(encoding="utf-8") if "file" in p else p["text"]
        p["title"], p["body"] = split_title(raw, p.get("title") or PurePosixPath(p.get("file", "")).stem)

    if dry:
        known = state["pages"]
        for p in pages:
            print("new " if p["key"] not in known else "    ", p["key"], "->", p["parent"])
        print("loose:", loose, "missing in repository:", gone)
        return

    docmost = Docmost()
    # The space was made once by hand (see backend/README.md); its id is kept beside the tree.
    space = state["space_id"] = state["space_id"] or (HOME / "space.id").read_text().strip()

    # First pass: every page exists, under its parent, in the order of the tree.
    for n, p in enumerate(pages):
        known = state["pages"].get(p["key"])
        parent_id = state["pages"][p["parent"]]["id"] if p["parent"] else None
        if not known:
            made = docmost.post("/pages/create", {"spaceId": space, "title": p["title"], **({"parentPageId": parent_id} if parent_id else {})})
            known = state["pages"][p["key"]] = {"id": made["id"], "slug": made["slugId"], "parent": parent_id, "position": None, "hash": None}
            print("created", p["key"])
        if known["parent"] != parent_id or known["position"] != position(n):
            docmost.post("/pages/move", {"pageId": known["id"], "position": position(n), **({"parentPageId": parent_id} if parent_id else {"parentPageId": None})})
            known["parent"], known["position"] = parent_id, position(n)
        state_file.write_text(json.dumps(state, ensure_ascii=False, indent=1))

    # Second pass: the body, with links pointing at pages, files uploaded and the rest on GitHub.
    links = {p["file"]: "/s/" + tree["space"] + "/p/" + state["pages"][p["key"]]["slug"] for p in pages if "file" in p}
    for p in pages:
        page = state["pages"][p["key"]]
        base = PurePosixPath(p.get("file", "x")).parent

        def one(m: re.Match) -> str:
            bang, label, raw, title = m.group(1), m.group(2), m.group(3), m.group(4) or ""
            target = raw[1:-1] if raw.startswith("<") else raw
            if re.match(r"^(https?:|mailto:|#)", target):
                return m.group(0)
            path, _, anchor = target.partition("#")
            if path.startswith("file:"):
                return "" if bang else label
            parts: list[str] = []
            for part in (base / unquote(path)).parts:
                if part == "..":
                    parts and parts.pop()
                elif part not in (".", ""):
                    parts.append(part)
            resolved = "/".join(parts)
            if resolved in links:
                return f"{bang}[{label}]({links[resolved]}{title})"
            file = REPO / resolved
            if PurePosixPath(resolved).suffix.lower() in FILES and file.is_file():
                digest = hashlib.sha256(file.read_bytes()).hexdigest()
                saved = state["files"].get(page["id"] + ":" + resolved)
                if not saved or saved["hash"] != digest:
                    saved = state["files"][page["id"] + ":" + resolved] = {"hash": digest, "url": docmost.upload(page["id"], file)}
                return f"{bang}[{label}]({saved['url']}{title})"
            if resolved in tracked:
                return f"{bang}[{label}]({GITHUB}{quote(resolved)}{'#' + anchor if anchor else ''}{title})"
            return "" if bang else label

        body = LINK.sub(one, p["body"])
        digest = hashlib.sha256((p["title"] + "\0" + body).encode()).hexdigest()
        if page["hash"] != digest:
            docmost.post("/pages/update", {"pageId": page["id"], "title": p["title"], "content": body, "format": "markdown", "operation": "replace"})
            page["hash"] = digest
            print("updated", p["key"])
        state_file.write_text(json.dumps(state, ensure_ascii=False, indent=1))
    # A document gone from the repository, or a section gone from the tree, goes to Docmost's trash, where it can be restored.
    current = {p["key"] for p in pages}
    for key in [k for k in state["pages"] if k not in current]:
        docmost.post("/pages/delete", {"pageId": state["pages"][key]["id"]})
        del state["pages"][key]
        state["files"] = {k: v for k, v in state["files"].items() if not k.startswith(key + ":")}
        state_file.write_text(json.dumps(state, ensure_ascii=False, indent=1))
        print("moved to trash", key)
    if loose:
        print("not placed in tree.json:", ", ".join(loose))
    if gone:
        print("in tree.json but not in the repository:", ", ".join(gone))


if __name__ == "__main__":
    main()
