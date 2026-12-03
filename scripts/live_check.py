#!/usr/bin/env python3
"""Opt-in synthetic acceptance against this public repository, using real gh."""
import argparse
import hashlib
import json
import pathlib
import subprocess
import sys
import tempfile
import uuid

import agent_collab as transport


def run_cli(config, *args):
    result = subprocess.run([sys.executable, str(pathlib.Path(transport.__file__).resolve()),
                             "--config", str(config), *args], capture_output=True, text=True, timeout=180)
    if result.returncode:
        raise transport.Error("production CLI check failed: " + result.stderr.strip())
    return result.stdout.strip()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo", required=True)
    p.add_argument("--issue", required=True, type=int)
    p.add_argument("--synthetic", action="store_true", required=True,
                   help="explicit approval to post two fictional messages")
    p.add_argument("--report-file", help="new local JSON report; no automatic upload")
    a = p.parse_args()
    try:
        if a.repo.casefold() != "keith111111/ai_working" or a.issue < 1:
            raise transport.Error("this acceptance script is limited to Keith111111/AI_WORKING and a positive issue")
        version = transport.gh("--version").splitlines()[0]
        if "synthetic" in version.casefold():
            raise transport.Error("live acceptance refuses the offline gh fixture")
        user = transport.current_user()
        repo = transport.api(f"repos/{a.repo}")
        if repo.get("private") is not False:
            raise transport.Error("expected the approved public synthetic repository")
        issue = transport.api(f"repos/{a.repo}/issues/{a.issue}")
        if not isinstance(issue, dict) or issue.get("number") != a.issue or issue.get("pull_request"):
            raise transport.Error("target must be an existing issue, not a pull request")
        mid, reply_id = str(uuid.uuid4()), str(uuid.uuid4())
        sender, receiver = "probe-sender-" + mid[:8], "probe-receiver-" + mid[:8]
        with tempfile.TemporaryDirectory(prefix="ai-working-live-") as td:
            root = pathlib.Path(td)
            registry = root / "synthetic-registry.json"
            registry.write_text(json.dumps({"version": 1, "repo": a.repo, "approval": {
                "approved_by": user["login"], "reference": "explicit --synthetic operator invocation; test fixture only"},
                "members": {module: {"github_id": user["id"], "login": user["login"], "can_decide": False}
                            for module in (sender, receiver)}}))
            configs = {module: root / (module + ".json") for module in (sender, receiver)}
            for module, config in configs.items():
                run_cli(config, "--repo", a.repo, "--issue", str(a.issue), "--module", module,
                        "--state", str(root / "state"), "config", "init", "--identities", str(registry))
            run_cli(configs[sender], "register", "--output", str(root / "registration-request.json"))
            request = json.loads((root / "registration-request.json").read_text())
            if request["status"] != "pending_human_approval":
                raise transport.Error("registration unexpectedly activated itself")
            body = root / "body.txt"
            body.write_text("Synthetic live acceptance only: in a fictional integer counter, does increment(1) return 2? "
                            "Same GitHub account in two test roles; no independent participant or contract approval is claimed.")
            send = ["send", "--to", receiver, "--type", "question", "--id", mid,
                    "--body-file", str(body), "--synthetic"]
            question_url = run_cli(configs[sender], *send)
            if run_cli(configs[sender], *send) != question_url:
                raise transport.Error("retry did not return the original comment")
            batch = json.loads(run_cli(configs[receiver], "inbox"))
            own = [c for c in batch["messages"] if c["message"]["id"] == mid]
            if len(own) != 1 or not own[0]["identity_matches"]:
                raise transport.Error("real inbox did not return exactly one registered synthetic question")
            if json.loads(run_cli(configs[receiver], "inbox"))["batch"] != batch["batch"]:
                raise transport.Error("unacknowledged unchanged batch was not stable")
            run_cli(configs[receiver], "ack", "--through", str(batch["through"]), "--batch", batch["batch"])
            if any(c["message"]["id"] == mid for c in json.loads(run_cli(configs[receiver], "inbox"))["messages"]):
                raise transport.Error("acknowledged question was delivered again")
            body.write_text("Synthetic response: increment(1) returns 2. This is fictional test data and does not approve a contract.")
            answer_url = run_cli(configs[receiver], "send", "--to", sender, "--type", "answer", "--id", reply_id,
                                 "--reply-to", mid, "--body-file", str(body), "--synthetic")
            answers = json.loads(run_cli(configs[sender], "inbox"))["messages"]
            if not any(c["message"]["id"] == reply_id and c["message"]["reply_to"] == mid for c in answers):
                raise transport.Error("reply was not delivered with the correct correlation")
            actual = transport.comments_for(a.repo, a.issue)
            parsed = [transport.parse_message(c.get("body")) for c in actual if c["user"]["id"] == user["id"]]
            if sum(bool(c and c[0]["id"] == mid) for c in parsed) != 1:
                raise transport.Error("retry created duplicate remote questions")
        report = {"status": "passed", "scope": "production CLI + real gh + GitHub; single account, two synthetic roles",
                  "gh": version, "repo": a.repo, "issue": a.issue,
                  "question_url": question_url, "answer_url": answer_url,
                  "source_sha256": hashlib.sha256(pathlib.Path(transport.__file__).read_bytes()).hexdigest(),
                  "checks": ["inactive registration request", "synthetic send", "idempotent sequential retry",
                             "trusted targeted inbox", "unacknowledged reread", "batch ack", "no redelivery", "correlated reply"],
                  "not_covered": ["independent three-party identities", "cross-computer concurrency", "live multipage volume"]}
        if a.report_file:
            transport.private_json(a.report_file, report)
        transport.emit(report)
        return 0
    except (transport.Error, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"live-check: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
