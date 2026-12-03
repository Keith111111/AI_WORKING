import importlib.util
import pathlib
import unittest

spec = importlib.util.spec_from_file_location("agent_collab", pathlib.Path(__file__).resolve().parents[1] / "scripts/agent_collab.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

def comment(cid, target, author="alice", mid="09f317a5-66de-4be2-b19f-a578066fdbda"):
    import json
    return {"id": cid, "user": {"login": author}, "body": json.dumps({
        "protocol": m.PROTOCOL, "from": "a", "to": [target],
        "type": "question", "id": mid, "reply_to": None}) + "\nhello"}

class SelectionTests(unittest.TestCase):
    def test_target(self):
        self.assertEqual(len(m.select([comment(1, "b")], 0, "b", {"alice": "a"})), 1)
        self.assertEqual(m.select([comment(1, "b")], 0, "c", {"alice": "a"}), [])
    def test_cursor_and_broadcast(self):
        self.assertEqual(m.select([comment(1, "*")], 1, "b", {}), [])
        self.assertEqual(len(m.select([comment(1, "*")], 0, "b", {})), 1)
    def test_duplicate_and_author(self):
        out = m.select([comment(1, "b"), comment(2, "b"), comment(3, "b", "mallory")], 0, "b", {"alice": "a"})
        self.assertEqual([x["comment_id"] for x in out], [1, 3])
        self.assertFalse(out[-1]["identity_matches"])
    def test_invalid(self):
        for body in ["hello", "[]", "null", '{"protocol":"agent-collab/1","to":{}}']:
            self.assertIsNone(m.parse_message(body))

if __name__ == "__main__":
    unittest.main()
