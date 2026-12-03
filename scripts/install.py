#!/usr/bin/env python3
"""Install CLI and a self-contained Skill in user-owned directories; never use sudo."""
import argparse
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def no_symlinks(path):
    for part in (path, *path.parents):
        if part.is_symlink():
            raise ValueError(f"refusing symlink installation path: {part}")


def atomic_write(path, data, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
            temporary = output.name
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--prefix", default="~/.local", help="CLI at PREFIX/bin/agent-collab")
    p.add_argument("--skill-dir", default="~/.agents/skills/agent-collab")
    p.add_argument("--require-gh", action="store_true", help="fail before installation if gh lacks --slurp")
    a = p.parse_args()
    try:
        if sys.version_info < (3, 10):
            raise ValueError("Python 3.10 or later is required")
        # abspath preserves symlinks so they can be rejected before any resolution.
        prefix = pathlib.Path(os.path.abspath(os.path.expanduser(a.prefix)))
        skill = pathlib.Path(os.path.abspath(os.path.expanduser(a.skill_dir)))
        no_symlinks(prefix)
        no_symlinks(skill)
        manifest = prefix / "share/agent-collab/install-manifest.json"
        no_symlinks(manifest)
        installed = shutil.which("gh") is not None
        ready = False
        if installed:
            result = subprocess.run(["gh", "api", "--help"], text=True, capture_output=True, timeout=15)
            ready = result.returncode == 0 and "--slurp" in result.stdout
        if a.require_gh and not ready:
            raise ValueError("install a current GitHub CLI first: https://cli.github.com/")
        files = {
            prefix / "bin/agent-collab": ((ROOT / "scripts/agent_collab.py").read_bytes(), 0o755),
            skill / "SKILL.md": ((ROOT / "skills/agent-collab/SKILL.md").read_bytes(), 0o644),
            skill / "scripts/agent_collab.py": ((ROOT / "scripts/agent_collab.py").read_bytes(), 0o755),
        }
        for name in ("protocol.md", "usage.md"):
            files[skill / "references" / name] = ((ROOT / "docs" / name).read_bytes(), 0o644)
        old = json.loads(manifest.read_text()) if manifest.exists() else {"files": {}}
        if not isinstance(old, dict) or not isinstance(old.get("files"), dict):
            raise ValueError("invalid previous installation manifest")
        for path, (data, _) in files.items():
            no_symlinks(path)
            if path.exists():
                current = sha(path.read_bytes())
                if current != sha(data) and old["files"].get(str(path)) != current:
                    raise ValueError(f"refusing to overwrite an unowned or locally edited file: {path}")
        # All destinations are checked before the first write.
        for path, (data, mode) in files.items():
            atomic_write(path, data, mode)
        value = {"version": 1, "files": {str(path): sha(data) for path, (data, _) in files.items()}}
        atomic_write(manifest, (json.dumps(value, indent=2) + "\n").encode(), 0o600)
        print(json.dumps({"installed": True, "cli": str(prefix / "bin/agent-collab"),
                          "skill": str(skill), "gh_ready": ready,
                          "next": "Run agent-collab doctor; authenticate with gh auth login --hostname github.com if needed"}, indent=2))
        return 0
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"install: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
