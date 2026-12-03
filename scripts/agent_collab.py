#!/usr/bin/env python3
"""Human-driven GitHub Issue collaboration. Standard library + GitHub CLI only."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
import pathlib
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import uuid

PROTOCOL = "agent-collab/1"
TYPES = {"question", "answer", "proposal", "decision", "change", "blocked", "result"}
MODULE = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
REPO = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*/[A-Za-z0-9_-][A-Za-z0-9_.-]*\Z")
CONFIG = "~/.config/agent-collab/config.json"
STATE = "~/.local/state/agent-collab"
CONFIG_KEYS = {"version", "repo", "issue", "module", "state", "identities", "registry_sha256"}


class Error(Exception):
    """An actionable error safe to print without exposing request bodies or credentials."""


def emit(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def positive(value):
    return type(value) is int and value > 0


def valid_uuid(value):
    if not isinstance(value, str):
        return False
    try:
        return str(uuid.UUID(value)) == value
    except ValueError:
        return False


def gh(*args, input_data=None):
    try:
        result = subprocess.run(["gh", *args], input=input_data, text=True,
                                capture_output=True, timeout=60, check=False)
    except FileNotFoundError as exc:
        raise Error("gh not found; install GitHub CLI: https://cli.github.com/") from exc
    except subprocess.TimeoutExpired as exc:
        raise Error("gh timed out; check connectivity and reconcile before retrying a write") from exc
    if result.returncode:
        # gh stderr can contain remote/untrusted data. Do not echo it into an Agent context.
        raise Error(f"gh failed (exit {result.returncode}); check gh auth status --hostname github.com and connectivity")
    return result.stdout


def api(endpoint, payload=None, paginate=False):
    args = ["api", "--hostname", "github.com"]
    if paginate:
        args += ["--paginate", "--slurp"]
    if payload is not None:
        args += ["--method", "POST", "--input", "-"]
    args.append(endpoint)
    try:
        return json.loads(gh(*args, input_data=json.dumps(payload) if payload is not None else None))
    except (ValueError, TypeError) as exc:
        raise Error("GitHub returned invalid JSON; no acknowledgement was made") from exc


def parse_message(body):
    if not isinstance(body, str):
        return None
    head, _, rest = body.partition("\n")
    try:
        obj = json.loads(head)
    except ValueError:
        return None
    if not isinstance(obj, dict) or set(obj) != {"protocol", "from", "to", "type", "id", "reply_to"}:
        return None
    targets = obj["to"]
    if (obj["protocol"] != PROTOCOL or not isinstance(obj["from"], str) or
            not MODULE.fullmatch(obj["from"]) or not isinstance(targets, list) or not targets or
            not all(isinstance(t, str) and (t == "*" or MODULE.fullmatch(t)) for t in targets) or
            len(set(targets)) != len(targets) or ("*" in targets and targets != ["*"]) or
            not isinstance(obj["type"], str) or obj["type"] not in TYPES or
            not valid_uuid(obj["id"]) or
            (obj["reply_to"] is not None and not valid_uuid(obj["reply_to"])) or not rest.strip()):
        return None
    if obj["type"] == "answer" and obj["reply_to"] is None:
        return None
    return obj, rest.strip()


def digest(meta, body):
    data = json.dumps([meta, body], sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def author_key(comment):
    user = comment["user"]
    return str(user["id"]) if positive(user.get("id")) else user["login"].casefold()


def identity_matches(comment, meta, identities):
    if "members" not in identities:
        # Compatibility for callers of the original pure selection helper only.
        # CLI registries always require pinned numeric account identities.
        return identities.get(comment["user"]["login"]) == meta["from"]
    member = identities["members"].get(meta["from"], {})
    return (member.get("github_id") == comment["user"].get("id") and
            member.get("login", "").casefold() == comment["user"]["login"].casefold())


def select(comments, cursor, module, identities, processed=None):
    messages = []
    seen = {key: set(values) for key, values in (processed or {}).items()}
    for c in sorted(comments, key=lambda c: c["id"]):
        if c["id"] <= cursor:
            continue
        parsed = parse_message(c.get("body"))
        if not parsed:
            continue
        meta, body = parsed
        if module not in meta["to"] and "*" not in meta["to"]:
            continue
        trusted = identity_matches(c, meta, identities)
        key, value = (author_key(c), meta["id"]), digest(meta, body)
        previous = seen.get(key, set())
        if trusted and value in previous:
            continue
        messages.append({"comment_id": c["id"], "author": c["user"]["login"],
                         "author_id": c["user"].get("id"), "identity_matches": trusted,
                         "decision_permitted": meta["type"] != "decision" or
                         identities.get("members", {}).get(meta["from"], {}).get("can_decide", False),
                         "id_conflict": trusted and bool(previous), "message": meta, "body": body})
        if trusted:
            seen.setdefault(key, set()).add(value)
    return messages


def read_json(path):
    try:
        return json.loads(pathlib.Path(path).expanduser().read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Error(f"cannot read valid JSON from {path}") from exc


def private_json(path, value, replace=False):
    path = pathlib.Path(path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink():
        raise Error("refusing a symlink output")
    # Exclusive creation is the default: registration cannot overwrite an approved registry.
    if replace:
        temp_name = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
                temp_name = output.name
                json.dump(value, output, ensure_ascii=False, indent=2)
                output.write("\n")
                output.flush()
                os.fsync(output.fileno())
            os.replace(temp_name, path)
        finally:
            if temp_name and os.path.exists(temp_name):
                os.unlink(temp_name)
        return
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(path, flags, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            os.chmod(path, 0o600)
            json.dump(value, output, ensure_ascii=False, indent=2)
            output.write("\n")
    except OSError as exc:
        raise Error(f"cannot write {path}; choose a new output or explicitly replace configuration") from exc


def load_registry(path, pin, repo):
    if not path or not isinstance(pin, str) or not re.fullmatch(r"[0-9a-f]{64}", pin):
        raise Error("a reviewed identities file and --registry-sha256 are required; use config init")
    try:
        raw = pathlib.Path(path).expanduser().read_bytes()
    except OSError as exc:
        raise Error("cannot read identities file") from exc
    if hashlib.sha256(raw).hexdigest() != pin:
        raise Error("identity registry changed; have the maintainer review it before reconfiguring")
    try:
        registry = json.loads(raw)
    except (ValueError, UnicodeError) as exc:
        raise Error("invalid identity registry JSON") from exc
    if (not isinstance(registry, dict) or registry.get("version") != 1 or
            not isinstance(registry.get("repo"), str) or registry["repo"].casefold() != repo.casefold() or
            not isinstance(registry.get("members"), dict) or not registry["members"] or
            not isinstance(registry.get("approval"), dict) or
            not all(isinstance(registry["approval"].get(k), str) and registry["approval"][k].strip()
                    for k in ("approved_by", "reference"))):
        raise Error("invalid approved registry; legacy login-to-module maps are review-only and must be migrated")
    for module, member in registry["members"].items():
        if (not MODULE.fullmatch(module) or not isinstance(member, dict) or
                not positive(member.get("github_id")) or not isinstance(member.get("login"), str) or
                not re.fullmatch(r"[A-Za-z0-9-]{1,39}", member["login"]) or
                type(member.get("can_decide", False)) is not bool):
            raise Error("invalid identity registry member")
    return registry


def comments_for(repo, issue):
    pages = api(f"repos/{repo}/issues/{issue}/comments?per_page=100", paginate=True)
    if not isinstance(pages, list) or not all(isinstance(page, list) for page in pages):
        raise Error("invalid comment pagination; no state advanced")
    comments = [c for page in pages for c in page]
    for c in comments:
        if (not isinstance(c, dict) or not positive(c.get("id")) or
                not isinstance(c.get("user"), dict) or not positive(c["user"].get("id")) or
                not isinstance(c["user"].get("login"), str) or
                (c.get("body") is not None and not isinstance(c["body"], str))):
            raise Error("invalid comment response; no state advanced")
    ids = [c["id"] for c in comments]
    if len(ids) != len(set(ids)):
        raise Error("overlapping comment pages; retry the read before acknowledging")
    return comments


@contextmanager
def state_db(root, repo, issue, module):
    path = pathlib.Path(root).expanduser() / repo.casefold() / str(issue) / (module + ".sqlite3")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink():
        raise Error("refusing a symlink state database")
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    os.close(fd)
    os.chmod(path, 0o600)
    db = sqlite3.connect(path, timeout=5, isolation_level=None)
    try:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS processed (author TEXT, mid TEXT, hash TEXT, PRIMARY KEY(author,mid,hash))")
        db.execute("CREATE TABLE IF NOT EXISTS outbox (mid TEXT PRIMARY KEY, hash TEXT, status TEXT, url TEXT)")
        if get_meta(db, "cursor") is None:
            legacy = path.with_suffix(".json")
            old = read_json(legacy) if legacy.exists() else {"cursor": 0}
            cursor = old.get("cursor") if isinstance(old, dict) else None
            if type(cursor) is not int or cursor < 0:
                raise Error("invalid legacy cursor; original state was left untouched")
            put_meta(db, "cursor", cursor)
            put_meta(db, "legacy_cursor_imported", legacy.exists())
        yield db
        db.commit()
    except sqlite3.OperationalError as exc:
        db.rollback()
        raise Error("local state is busy or unavailable; retry after the other process finishes") from exc
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def get_meta(db, key):
    row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def put_meta(db, key, value):
    db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, json.dumps(value)))


def inbox(a, registry):
    comments = comments_for(a.repo, a.issue)
    with state_db(a.state, a.repo, a.issue, a.module) as db:
        cursor = get_meta(db, "cursor")
        processed = {}
        for author, mid, value in db.execute("SELECT author,mid,hash FROM processed"):
            processed.setdefault((author, mid), set()).add(value)
        selected = select(comments, cursor, a.module, registry, processed)
        trusted = [c for c in selected if c["identity_matches"] and c["decision_permitted"] and not c["id_conflict"]]
        review = [dict(c, reason="id_conflict" if c["id_conflict"] else
                       "unregistered_identity" if not c["identity_matches"] else "decision_not_permitted")
                  for c in selected if c not in trusted]
        for c in comments:
            if c["id"] > cursor and parse_message(c.get("body")) is None:
                review.append({"comment_id": c["id"], "author": c["user"]["login"],
                               "reason": "human_or_invalid_protocol", "body": c.get("body") or ""})
        through = max([cursor] + [c["id"] for c in comments])
        receipt = {"cursor": cursor, "through": through, "registry_sha256": a.registry_sha256,
                   "processed": [[str(c["author_id"]), c["message"]["id"], digest(c["message"], c["body"])]
                                 for c in selected if c["identity_matches"]]}
        # Identical rereads have the same receipt; a changed snapshot invalidates the old one.
        receipt["batch"] = hashlib.sha256(json.dumps([receipt, selected, review], sort_keys=True).encode()).hexdigest()
        put_meta(db, "pending", receipt)
        result = {"cursor": cursor, "through": through, "batch": receipt["batch"],
                  "messages": trusted, "review": sorted(review, key=lambda c: c["comment_id"]),
                  "legacy_cursor_imported": get_meta(db, "legacy_cursor_imported")}
    emit(result)


def acknowledge(a):
    with state_db(a.state, a.repo, a.issue, a.module) as db:
        cursor, pending = get_meta(db, "cursor"), get_meta(db, "pending")
        if (not pending or pending["cursor"] != cursor or a.through != pending["through"] or
                (a.batch is not None and a.batch != pending["batch"])):
            raise Error("ack must match the current inbox batch and through value; reread inbox first")
        if a.through < cursor:
            raise Error("cursor cannot move backwards")
        for entry in pending["processed"]:
            db.execute("INSERT OR IGNORE INTO processed VALUES (?,?,?)", entry)
        put_meta(db, "cursor", a.through)
        put_meta(db, "pending", None)
    emit({"acknowledged_through": a.through})


def current_user():
    user = api("user")
    if not isinstance(user, dict) or not positive(user.get("id")) or not isinstance(user.get("login"), str):
        raise Error("invalid authenticated GitHub identity")
    return user


def own_identity(a, registry):
    user = current_user()
    fake_comment = {"user": user}
    if not identity_matches(fake_comment, {"from": a.module}, registry):
        raise Error("authenticated account is not registered for this module")
    return user


def matching_remote(comments, user, mid, wanted):
    found = []
    for c in comments:
        parsed = parse_message(c.get("body"))
        if c["user"]["id"] == user["id"] and parsed and parsed[0]["id"] == mid:
            if digest(*parsed) != wanted:
                raise Error("message ID already exists with a different payload; do not reuse this ID")
            found.append(c)
    if len(found) > 1:
        raise Error("multiple remote comments already use this ID; inspect the issue manually")
    return found[0] if found else None


def safe_url(comment, repo, issue):
    url = comment.get("html_url")
    expected = f"https://github.com/{repo}/issues/{issue}#issuecomment-{comment['id']}"
    if not isinstance(url, str) or url.casefold() != expected.casefold():
        raise Error("unexpected comment URL; inspect the issue before retrying")
    return url


def send(a, registry):
    if not valid_uuid(a.id) or (a.reply_to is not None and not valid_uuid(a.reply_to)):
        raise Error("--id and --reply-to must be canonical lowercase UUIDs")
    if not all(t == "*" or t in registry["members"] for t in a.to):
        raise Error("recipient is not in the approved registry")
    if a.type == "decision" and not registry["members"][a.module].get("can_decide", False):
        raise Error("module is not permitted to publish decision messages")
    try:
        body = pathlib.Path(a.body_file).expanduser().read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError) as exc:
        raise Error("cannot read UTF-8 body file") from exc
    meta = {"protocol": PROTOCOL, "from": a.module, "to": a.to,
            "type": a.type, "id": a.id, "reply_to": a.reply_to}
    payload = json.dumps(meta, separators=(",", ":")) + "\n\n" + body
    if parse_message(payload) is None or len(payload) > 60000:
        raise Error("invalid message or body too large (maximum complete message: 60000 characters)")
    user = own_identity(a, registry)
    repo = api(f"repos/{a.repo}")
    if not isinstance(repo, dict) or type(repo.get("private")) is not bool:
        raise Error("could not verify repository visibility")
    if not repo["private"] and not a.synthetic:
        raise Error("public repository: --synthetic is required for each send; review content manually")
    wanted = digest(meta, body)
    comments = comments_for(a.repo, a.issue)
    if a.reply_to:
        parents = [c for c in comments if (parse_message(c.get("body")) or ({}, ""))[0].get("id") == a.reply_to]
        parents = [c for c in parents if identity_matches(c, parse_message(c["body"])[0], registry)
                   and (a.module in parse_message(c["body"])[0]["to"] or "*" in parse_message(c["body"])[0]["to"])]
        if len(parents) != 1:
            raise Error("reply target must be one trusted message addressed to this module in this issue")
        if parse_message(parents[0]["body"])[0]["type"] in {"answer", "result"} and not a.allow_terminal_reply:
            raise Error("answer/result does not trigger a reply; explicit --allow-terminal-reply requires human review")
    remote = matching_remote(comments, user, a.id, wanted)
    with state_db(a.state, a.repo, a.issue, a.module) as db:
        prior = db.execute("SELECT hash,status,url FROM outbox WHERE mid=?", (a.id,)).fetchone()
        if prior and prior[0] != wanted:
            raise Error("local message ID is bound to a different payload")
        if remote:
            url = safe_url(remote, a.repo, a.issue)
            db.execute("INSERT OR REPLACE INTO outbox VALUES (?,?,?,?)", (a.id, wanted, "sent", url))
        else:
            if prior and prior[1] != "retryable":
                raise Error("send outcome pending or previously sent; reconcile on GitHub; do not blindly resend")
            if db.execute("SELECT 1 FROM outbox WHERE status='pending'").fetchone():
                raise Error("another send has an unknown outcome; reconcile it before sending more messages")
            db.execute("INSERT OR REPLACE INTO outbox VALUES (?,?,?,?)", (a.id, wanted, "pending", None))
    if remote:
        print(url)
        return
    # The committed pending marker claims the write before POST. Concurrent processes cannot POST again.
    try:
        posted = api(f"repos/{a.repo}/issues/{a.issue}/comments", {"body": payload})
        if (not isinstance(posted, dict) or not positive(posted.get("id")) or
                posted.get("user", {}).get("id") != user["id"] or
                parse_message(posted.get("body")) != (meta, body)):
            raise Error("unexpected POST response")
        url = safe_url(posted, a.repo, a.issue)
    except Error as exc:
        raise Error("send outcome unknown; reuse this ID to reconcile; never change the ID to hide a failed send") from exc
    with state_db(a.state, a.repo, a.issue, a.module) as db:
        db.execute("UPDATE outbox SET status='sent',url=? WHERE mid=?", (url, a.id))
    print(url)


def recover(a, registry):
    if not valid_uuid(a.id) or not a.confirm_not_posted:
        raise Error("recover requires a UUID and --confirm-not-posted after human inspection")
    user = own_identity(a, registry)
    comments = comments_for(a.repo, a.issue)
    with state_db(a.state, a.repo, a.issue, a.module) as db:
        row = db.execute("SELECT hash,status FROM outbox WHERE mid=?", (a.id,)).fetchone()
        if not row or row[1] != "pending":
            raise Error("only a locally pending send can be recovered")
        if matching_remote(comments, user, a.id, row[0]):
            raise Error("message exists remotely; retry send with the original payload to reconcile")
        db.execute("UPDATE outbox SET status='retryable' WHERE mid=?", (a.id,))
    emit({"retryable_id": a.id, "warning": "human override; a delayed remote write can still duplicate"})


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config", default=CONFIG)
    for flag in ("repo", "issue", "module", "state", "identities", "registry-sha256"):
        p.add_argument("--" + flag, type=int if flag == "issue" else str)
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("inbox", "send", "recover"):
        child = sub.add_parser(name)
        child.add_argument("--identities", default=argparse.SUPPRESS)
        child.add_argument("--registry-sha256", default=argparse.SUPPRESS)
        if name == "send":
            child.add_argument("--to", required=True, nargs="+")
            child.add_argument("--type", required=True, choices=sorted(TYPES))
            child.add_argument("--body-file", required=True)
            child.add_argument("--reply-to")
            child.add_argument("--id", required=True)
            child.add_argument("--synthetic", action="store_true")
            child.add_argument("--allow-terminal-reply", action="store_true")
        elif name == "recover":
            child.add_argument("--id", required=True)
            child.add_argument("--confirm-not-posted", action="store_true")
    ack = sub.add_parser("ack")
    ack.add_argument("--through", required=True, type=int)
    ack.add_argument("--batch", required=True, help="exact batch receipt returned by inbox")
    register = sub.add_parser("register")
    register.add_argument("--output", required=True, help="new local request file, never an approved registry")
    config = sub.add_parser("config")
    config.add_argument("action", choices=["init", "show", "check"])
    config.add_argument("--identities", default=argparse.SUPPRESS)
    config.add_argument("--registry-sha256", default=argparse.SUPPRESS)
    config.add_argument("--replace", action="store_true")
    sub.add_parser("doctor")
    return p


def main(argv=None):
    p = parser()
    a = p.parse_args(argv)
    try:
        supplied_pin = a.registry_sha256
        config_path = pathlib.Path(a.config).expanduser()
        cfg = read_json(config_path) if config_path.exists() else {}
        if not isinstance(cfg, dict) or set(cfg) - CONFIG_KEYS or (cfg and cfg.get("version") != 1):
            raise Error("invalid configuration or unknown keys; configuration must not contain credentials")
        if any(key in cfg and not isinstance(cfg[key], str) for key in CONFIG_KEYS - {"version", "issue"}):
            raise Error("configuration paths and identifiers must be strings")
        for key in CONFIG_KEYS - {"version"}:
            if getattr(a, key, None) is None:
                setattr(a, key, cfg.get(key))
        a.state = a.state or STATE
        if a.command == "doctor":
            installed = shutil.which("gh") is not None
            authenticated = False
            if installed:
                try:
                    gh("auth", "status", "--hostname", "github.com")
                    authenticated = True
                except Error:
                    pass
            emit({"python": sys.version.split()[0], "sqlite": sqlite3.sqlite_version,
                  "gh_installed": installed, "gh_authenticated": authenticated})
            return 0 if installed and authenticated else 1
        if a.command == "config" and a.action == "show":
            emit(cfg)
            return 0
        if (not isinstance(a.repo, str) or not REPO.fullmatch(a.repo) or
                not positive(a.issue) or not isinstance(a.module, str) or not MODULE.fullmatch(a.module)):
            raise Error("valid --repo owner/repo, positive --issue and --module are required (or config init)")
        a.repo = a.repo.casefold()
        if a.command == "register":
            user = current_user()
            private_json(a.output, {"version": 1, "repo": a.repo, "module": a.module,
                                    "github_id": user["id"], "login": user["login"],
                                    "requested_role": "participant", "status": "pending_human_approval"})
            emit({"request_file": str(pathlib.Path(a.output).expanduser().resolve()), "active": False})
            return 0
        if a.command == "ack":
            acknowledge(a)
            return 0
        if a.command == "config" and a.action == "init":
            if not a.identities:
                raise Error("config init requires --identities reviewed-registry.json")
            if not supplied_pin:
                a.registry_sha256 = hashlib.sha256(pathlib.Path(a.identities).expanduser().read_bytes()).hexdigest()
        registry = load_registry(a.identities, a.registry_sha256, a.repo)
        if a.module not in registry["members"]:
            raise Error("module is not present in the approved registry")
        if a.command == "config":
            if a.action == "init":
                value = {"version": 1, "repo": a.repo, "issue": a.issue, "module": a.module,
                         "state": str(pathlib.Path(a.state).expanduser().resolve()),
                         "identities": str(pathlib.Path(a.identities).expanduser().resolve()),
                         "registry_sha256": a.registry_sha256}
                private_json(config_path, value, replace=a.replace)
            emit({"configuration": "valid", "registry_sha256": a.registry_sha256})
        elif a.command == "inbox":
            inbox(a, registry)
        elif a.command == "send":
            send(a, registry)
        elif a.command == "recover":
            recover(a, registry)
        return 0
    except (Error, OSError, UnicodeError, sqlite3.Error) as exc:
        print(f"agent-collab: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
