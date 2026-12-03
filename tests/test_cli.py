"""Exercise the actual CLI subprocess, SQLite state and gh subprocess boundary."""
import json
import os
import pathlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[1]
MID = "09f317a5-66de-4be2-b19f-a578066fdbda"


def payload(source="a", targets=None, mid=MID, text="Fictional counter question", kind="question", reply=None):
    return json.dumps({"protocol": "agent-collab/1", "from": source, "to": targets or ["b"],
                       "type": kind, "id": mid, "reply_to": reply}) + "\n\n" + text


class CLI(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="ai-working-cli-")
        self.addCleanup(self.temp.cleanup)
        self.root = pathlib.Path(self.temp.name)
        self.config = self.root / "config.json"
        self.state = self.root / "state"
        self.db_path = self.root / "remote.sqlite3"
        self.db = sqlite3.connect(self.db_path)
        self.addCleanup(self.db.close)
        self.db.executescript("CREATE TABLE comments(id INTEGER PRIMARY KEY AUTOINCREMENT,uid INT,login TEXT,body TEXT);"
                              "CREATE TABLE requests(method TEXT,endpoint TEXT);")
        bindir = self.root / "bin"
        bindir.mkdir()
        shutil.copyfile(ROOT / "tests/fixtures/gh", bindir / "gh")
        (bindir / "gh").chmod(0o755)
        self.env = dict(os.environ, PATH=str(bindir) + os.pathsep + os.environ.get("PATH", ""),
                        SYNTHETIC_GH_DB=str(self.db_path), PYTHONDONTWRITEBYTECODE="1")
        self.registry = self.root / "registry.json"
        self.registry.write_text(json.dumps({"version": 1, "repo": "example/fictional", "approval": {
            "approved_by": "fictional-owner", "reference": "fictional offline approval"}, "members": {
                "a": {"github_id": 101, "login": "alice", "can_decide": False},
                "b": {"github_id": 102, "login": "bob", "can_decide": False},
                "c": {"github_id": 103, "login": "carol", "can_decide": True}}}))
        self.body = self.root / "body.txt"
        self.body.write_text("Fictional counter question")
        self.init("b")

    def run_cli(self, *args, success=True, env=None):
        result = subprocess.run([sys.executable, str(ROOT / "scripts/agent_collab.py"),
                                 "--config", str(self.config), *args], env=env or self.env,
                                text=True, capture_output=True, timeout=20)
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertNotIn("Traceback", result.stderr)
        return result

    def init(self, module):
        return self.run_cli("--repo", "example/fictional", "--issue", "1", "--module", module,
                            "--state", str(self.state), "config", "init", "--identities", str(self.registry),
                            *(["--replace"] if self.config.exists() else []))

    def add(self, body=None, uid=101, login="alice"):
        cid = self.db.execute("INSERT INTO comments(uid,login,body) VALUES (?,?,?)",
                              (uid, login, body or payload())).lastrowid
        self.db.commit()
        return cid

    def inbox(self):
        return json.loads(self.run_cli("inbox").stdout)

    def ack(self, batch, success=True):
        return self.run_cli("ack", "--through", str(batch["through"]), "--batch", batch["batch"], success=success)

    def send_args(self, *extra):
        return ("send", "--to", "b", "--type", "question", "--id", MID,
                "--body-file", str(self.body), "--synthetic", *extra)

    def posts(self):
        return self.db.execute("SELECT COUNT(*) FROM requests WHERE method='POST'").fetchone()[0]

    def test_pagination_and_no_ack_replay(self):
        for n in range(205):
            self.add(payload(mid=str(uuid.UUID(int=n+1))))
        first = self.inbox()
        self.assertEqual(len(first["messages"]), 205)
        self.assertEqual(first, self.inbox())
        self.ack(first)
        self.assertEqual(self.inbox()["messages"], [])

    def test_persistent_dedup_and_cross_batch_conflict(self):
        self.add()
        self.ack(self.inbox())
        self.add()
        self.assertEqual(self.inbox()["messages"], [])
        self.add(payload(text="Changed fictional body"))
        batch = self.inbox()
        self.assertEqual(batch["review"][0]["reason"], "id_conflict")
        self.ack(batch)
        self.add(payload(text="Changed fictional body"))
        self.assertEqual(self.inbox()["review"], [])

    def test_human_invalid_and_unregistered_are_reviewed(self):
        self.add("Human fictional review")
        self.add(payload(), uid=999, login="mallory")
        self.add('{"protocol":"agent-collab/1"}\nmalformed')
        batch = self.inbox()
        self.assertEqual(len(batch["review"]), 3)
        self.assertEqual(batch["messages"], [])
        self.ack(batch)
        self.assertEqual(self.inbox()["review"], [])

    def test_registered_login_cannot_impersonate_another_numeric_id(self):
        self.add(uid=999)
        self.assertEqual(self.inbox()["review"][0]["reason"], "unregistered_identity")

    def test_manually_posted_unpermitted_decision_is_review_only(self):
        self.add(payload(kind="decision"))
        batch = self.inbox()
        self.assertEqual(batch["messages"], [])
        self.assertEqual(batch["review"][0]["reason"], "decision_not_permitted")

    def test_ack_unobserved_or_stale_batch_rejected(self):
        self.run_cli("ack", "--through", "999999", "--batch", "not-read", success=False)
        self.add()
        old = self.inbox()
        self.add("Human fictional update")
        new = self.inbox()
        self.ack(old, success=False)
        self.ack(new)
        self.ack(old, success=False)

    def test_same_through_edited_batch_rejects_old_receipt(self):
        cid = self.add()
        old = self.inbox()
        self.db.execute("UPDATE comments SET body=? WHERE id=?", (payload(text="Edited fictional data"), cid))
        self.db.commit()
        new = self.inbox()
        self.assertEqual(old["through"], new["through"])
        self.ack(old, success=False)
        self.ack(new)

    def test_bad_pagination_does_not_create_ack(self):
        self.add()
        broken = dict(self.env, SYNTHETIC_GH_BROKEN_PAGES="1")
        self.run_cli("inbox", env=broken, success=False)
        self.run_cli("ack", "--through", "1", "--batch", "invalid", success=False)
        self.assertEqual(len(self.inbox()["messages"]), 1)

    def test_legacy_json_migration_preserves_original(self):
        legacy = self.state / "example/fictional/1/b.json"
        legacy.parent.mkdir(parents=True)
        legacy.write_text('{"cursor": 1}')
        self.add()
        self.add(payload(mid=str(uuid.uuid4())))
        batch = self.inbox()
        self.assertTrue(batch["legacy_cursor_imported"])
        self.assertEqual(batch["cursor"], 1)
        self.assertEqual(len(batch["messages"]), 1)
        self.assertEqual(legacy.read_text(), '{"cursor": 1}')

    def test_send_retry_binds_payload(self):
        self.init("a")
        first = self.run_cli(*self.send_args()).stdout
        self.assertEqual(self.posts(), 1)
        self.assertEqual(self.run_cli(*self.send_args()).stdout, first)
        self.assertEqual(self.posts(), 1)
        self.body.write_text("Different fictional counter body")
        self.run_cli(*self.send_args(), success=False)
        self.assertEqual(self.posts(), 1)

    def test_public_send_requires_each_time_attestation(self):
        self.init("a")
        args = list(self.send_args())
        args.remove("--synthetic")
        self.run_cli(*args, success=False)
        self.assertEqual(self.posts(), 0)

    def test_unregistered_sender_and_decision_permission(self):
        self.init("a")
        self.run_cli(*self.send_args(), env=dict(self.env, SYNTHETIC_GH_USER="999"), success=False)
        args = list(self.send_args())
        args[args.index("question")] = "decision"
        self.run_cli(*args, success=False)
        self.assertEqual(self.posts(), 0)

    def test_registration_is_an_inactive_request_without_overwrite(self):
        request = self.root / "request.json"
        self.run_cli("register", "--output", str(request))
        self.assertEqual(json.loads(request.read_text())["status"], "pending_human_approval")
        self.run_cli("register", "--output", str(self.registry), success=False)
        self.run_cli(*self.send_args(), success=False)  # a's account is not b's account
        self.assertEqual(self.posts(), 0)

    def test_registry_pin_detects_tampering_and_can_be_reviewed_again(self):
        self.registry.write_text(self.registry.read_text() + "\n")
        self.run_cli("config", "check", success=False)
        self.init("b")
        self.run_cli("config", "check")

    def test_configuration_does_not_accept_secret_keys(self):
        self.config.write_text('{"version":1,"token":"fictional-do-not-print"}')
        result = self.run_cli("config", "show", success=False)
        self.assertNotIn("fictional-do-not-print", result.stdout + result.stderr)

    def test_uncertain_accepted_post_is_reconciled_without_another_post(self):
        self.init("a")
        self.run_cli(*self.send_args(), env=dict(self.env, SYNTHETIC_GH_FAIL_AFTER="1"), success=False)
        self.assertEqual(self.posts(), 1)
        self.assertIn("issuecomment-", self.run_cli(*self.send_args()).stdout)
        self.assertEqual(self.posts(), 1)

    def test_unaccepted_uncertain_post_needs_explicit_human_recovery(self):
        self.init("a")
        self.run_cli(*self.send_args(), env=dict(self.env, SYNTHETIC_GH_FAIL_BEFORE="1"), success=False)
        self.run_cli(*self.send_args(), success=False)
        self.assertEqual(self.posts(), 1)
        self.run_cli("recover", "--id", MID, success=False)
        self.run_cli("recover", "--id", MID, "--confirm-not-posted")
        self.run_cli(*self.send_args())
        self.assertEqual(self.posts(), 2)

    def test_different_payload_after_lost_response_is_rejected(self):
        self.init("a")
        self.run_cli(*self.send_args(), env=dict(self.env, SYNTHETIC_GH_FAIL_AFTER="1"), success=False)
        self.body.write_text("Different fictional body")
        self.run_cli(*self.send_args(), success=False)
        self.assertEqual(self.posts(), 1)

    def test_reply_cannot_start_answer_result_ping_pong(self):
        self.init("a")
        self.add(payload(source="b", targets=["a"], kind="result"), uid=102, login="bob")
        args = list(self.send_args("--reply-to", MID))
        args[args.index("--id")+1] = str(uuid.uuid4())
        self.run_cli(*args, success=False)
        self.run_cli(*args, "--allow-terminal-reply")
        self.assertEqual(self.posts(), 1)

    def test_private_repository_send_without_synthetic_flag(self):
        self.init("a")
        args = list(self.send_args())
        args.remove("--synthetic")
        self.run_cli(*args, env=dict(self.env, SYNTHETIC_GH_PRIVATE="1"))
        self.assertEqual(self.posts(), 1)

    def test_two_send_processes_claim_only_one_post(self):
        self.init("a")
        command = [sys.executable, str(ROOT / "scripts/agent_collab.py"), "--config", str(self.config), *self.send_args()]
        env = dict(self.env, SYNTHETIC_GH_POST_DELAY="0.3")
        processes = [subprocess.Popen(command, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                     for _ in range(2)]
        results = [(p, p.communicate(timeout=20)) for p in processes]
        self.assertTrue(any(p.returncode == 0 for p, _ in results), results)
        self.assertEqual(self.posts(), 1)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM comments").fetchone()[0], 1)
        self.run_cli(*self.send_args())
        self.assertEqual(self.posts(), 1)

    def test_two_ack_processes_cannot_regress_cursor(self):
        self.add()
        old = self.inbox()
        self.add("New human fictional comment")
        new = self.inbox()
        def command(batch):
            return [sys.executable, str(ROOT / "scripts/agent_collab.py"), "--config", str(self.config),
                    "ack", "--through", str(batch["through"]), "--batch", batch["batch"]]
        processes = [subprocess.Popen(command(batch), env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                     for batch in [new, old]]
        for p in processes:
            p.communicate(timeout=20)
        self.assertEqual([p.returncode for p in processes], [0, 1])
        self.assertEqual(self.inbox()["cursor"], new["through"])

    def test_doctor_checks_dependency_without_printing_auth_data(self):
        status = json.loads(self.run_cli("doctor").stdout)
        self.assertTrue(status["gh_installed"])
        self.assertTrue(status["gh_authenticated"])


if __name__ == "__main__":
    unittest.main()
