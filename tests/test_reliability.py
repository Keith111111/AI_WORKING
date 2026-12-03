"""Regression probes use fictional identities and isolated local state only."""
import importlib.util
import json
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("transport", ROOT / "scripts/agent_collab.py")
m = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(m)
MID = "09f317a5-66de-4be2-b19f-a578066fdbda"


def comment(cid, author="alice", source="a", mid=MID, target="b", text="Fictional counter question"):
    return {"id": cid, "user": {"id": {"alice": 101, "bob": 102}.get(author, 999), "login": author},
            "body": json.dumps({"protocol": m.PROTOCOL, "from": source, "to": [target],
                                "type": "question", "id": mid, "reply_to": None}) + "\n\n" + text,
            "html_url": f"https://github.com/example/fictional/issues/1#issuecomment-{cid}"}


class ReliabilityRegressionTests(unittest.TestCase):
    def test_different_registered_authors_do_not_suppress_each_other(self):
        out = m.select([comment(1), comment(2, "bob", "c")], 0, "b", {"alice": "a", "bob": "c"})
        self.assertEqual([c["author"] for c in out], ["alice", "bob"])

    def test_same_id_different_payload_is_visible_as_conflict(self):
        out = m.select([comment(1), comment(2, text="Changed fictional payload")], 0, "b", {"alice": "a"})
        self.assertEqual(len(out), 2)
        self.assertTrue(out[-1]["id_conflict"])

    def test_invalid_reply_reference_is_rejected(self):
        c = comment(1)
        head, _, rest = c["body"].partition("\n")
        meta = json.loads(head)
        meta["reply_to"] = {"invalid": "object"}
        self.assertIsNone(m.parse_message(json.dumps(meta) + "\n" + rest))


if __name__ == "__main__":
    unittest.main()
