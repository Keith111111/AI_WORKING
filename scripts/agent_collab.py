#!/usr/bin/env python3
"""Pull-based GitHub Issue transport. Python 3 standard library + gh."""
import argparse
import json
import os
import pathlib
import subprocess
import tempfile
import uuid

PROTOCOL = "agent-collab/1"
TYPES = {"question", "answer", "proposal", "decision", "change", "blocked", "result"}

def gh(*args):
    return subprocess.check_output(["gh", *args], text=True)

def parse_message(body):
    head, _, rest = body.partition("\n")
    try:
        obj = json.loads(head)
    except (ValueError, TypeError):
        return None
    if not isinstance(obj, dict) or obj.get("protocol") != PROTOCOL:
        return None
    targets = obj.get("to")
    if (not isinstance(targets, list) or not targets or
            not all(isinstance(t, str) and t for t in targets) or
            not isinstance(obj.get("from"), str) or
            not isinstance(obj.get("id"), str) or
            not isinstance(obj.get("type"), str) or obj["type"] not in TYPES):
        return None
    return obj, rest.strip()

def select(comments, cursor, module, identities):
    messages, seen = [], set()
    for c in sorted(comments, key=lambda c: c["id"]):
        if c["id"] <= cursor:
            continue
        parsed = parse_message(c.get("body") or "")
        if not parsed:
            continue
        meta, body = parsed
        if module not in meta["to"] and "*" not in meta["to"]:
            continue
        author = c["user"]["login"]
        trusted = identities.get(author) == meta["from"]
        if trusted and meta["id"] in seen:
            continue
        if trusted:
            seen.add(meta["id"])
        messages.append({"comment_id": c["id"], "author": author,
                         "identity_matches": trusted, "message": meta, "body": body})
    return messages

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--repo", required=True, help="owner/repo")
    p.add_argument("--issue", required=True, type=int)
    p.add_argument("--module", required=True)
    p.add_argument("--state", default="~/.local/state/agent-collab")
    sub = p.add_subparsers(dest="command", required=True)
    inbox = sub.add_parser("inbox")
    inbox.add_argument("--identities", required=True, help="local JSON mapping GitHub login to module")
    ack = sub.add_parser("ack")
    ack.add_argument("--through", required=True, type=int)
    send = sub.add_parser("send")
    send.add_argument("--to", required=True, nargs="+")
    send.add_argument("--type", required=True, choices=sorted(TYPES))
    send.add_argument("--body-file", required=True)
    send.add_argument("--reply-to")
    send.add_argument("--id", required=True, help="Stable UUID; reuse on retry")
    send.add_argument("--synthetic", action="store_true", help="Explicitly attest public data is synthetic")
    a = p.parse_args()
    import re
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", a.repo) or a.issue < 1 or not re.fullmatch(r"[A-Za-z0-9_-]+", a.module):
        p.error("invalid repo, issue or module")
    path = pathlib.Path(a.state).expanduser() / a.repo / str(a.issue) / (a.module + ".json")
    cursor = json.loads(path.read_text())["cursor"] if path.exists() else 0
    endpoint = f"repos/{a.repo}/issues/{a.issue}/comments"
    if a.command == "ack":
        if a.through < cursor:
            p.error("cursor cannot move backwards")
        # One consumer process per module/issue; acknowledge only a processed batch.
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
            json.dump({"cursor": a.through}, f)
            tmp = f.name
        os.replace(tmp, path)
        return
    pages = json.loads(gh("api", "--paginate", "--slurp", endpoint + "?per_page=100"))
    comments = [c for page in pages for c in page]
    if a.command == "inbox":
        identities = json.loads(pathlib.Path(a.identities).read_text())
        print(json.dumps({"cursor": cursor, "through": max([cursor] + [c["id"] for c in comments]),
                          "messages": select(comments, cursor, a.module, identities)}, ensure_ascii=False, indent=2))
        return
    visibility = json.loads(gh("repo", "view", a.repo, "--json", "visibility"))["visibility"]
    if visibility != "PRIVATE" and not a.synthetic:
        p.error("non-private repository: only explicitly synthetic content is allowed")
    uuid.UUID(a.id)
    body = pathlib.Path(a.body_file).read_text(encoding="utf-8").strip()
    if not body:
        p.error("empty body")
    login = gh("api", "user", "--jq", ".login").strip()
    for c in comments:
        parsed = parse_message(c.get("body") or "")
        if parsed and c["user"]["login"] == login and parsed[0]["id"] == a.id:
            print(c["html_url"])
            return
    meta = {"protocol": PROTOCOL, "from": a.module, "to": a.to,
            "type": a.type, "id": a.id, "reply_to": a.reply_to}
    payload = json.dumps(meta, separators=(",", ":")) + "\n\n" + body
    print(gh("issue", "comment", str(a.issue), "--repo", a.repo, "--body", payload).strip())

if __name__ == "__main__":
    main()
