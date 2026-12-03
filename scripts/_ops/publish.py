"""Publish a REVIEWED ops change set as one commit on a new branch (GitHub API).

    python -m scripts._ops.publish REPO BASE BRANCH ROOT MESSAGE_FILE AUTHOR FILE...

``ROOT`` is the reviewed tree (the reviewer's copy of the agent's worktree);
each ``FILE`` (relative to ROOT) is uploaded as a blob and committed on top of
``BASE``'s current head; a ``FILE`` missing from ROOT is deleted. ``AUTHOR`` is
``name|email`` (the agent identity). The agent never holds a GitHub
credential: this runs outside the container, under the reviewer's ``gh``.
Refuses when ``BASE`` moved away from ``--expect-base`` (the tree the agent saw).
"""

from __future__ import annotations

import argparse
import base64
import json
import subprocess
import sys
from pathlib import Path


def gh(method: str, path: str, body: dict | None = None) -> dict:
    cmd = ["gh", "api", "-X", method, path]
    payload = None
    if body is not None:
        cmd += ["--input", "-"]
        payload = json.dumps(body)  # stx-allow: STX-IO006 (reason: API request body)
    out = subprocess.run(cmd, input=payload, capture_output=True, text=True, check=True)
    return json.loads(out.stdout) if out.stdout.strip() else {}  # stx-allow: STX-IO006


def tree_entries(root: Path, files: list[str], blob) -> list[dict]:
    """Git tree entries for ``files``: a blob per present file, a deletion
    (``sha: None``) per file absent from ``root``."""
    entries = []
    for rel in files:
        path = root / rel
        # repository file upload, not research input
        data = path.read_bytes() if path.is_file() else None  # stx-allow: STX-IO017
        sha = blob(data) if data is not None else None
        entries.append({"path": rel, "mode": "100644", "type": "blob", "sha": sha})
    return entries


def publish(repo, base, branch, root, message, author, files, expect_base=None) -> dict:
    head = gh("GET", f"repos/{repo}/git/ref/heads/{base}")["object"]["sha"]
    if expect_base and head != expect_base:
        raise RuntimeError(
            f"{repo}:{base} moved to {head} (agent saw {expect_base}); rerun"
        )
    tree = gh("GET", f"repos/{repo}/git/commits/{head}")["tree"]["sha"]

    def blob(data: bytes) -> str:
        body = {"content": base64.b64encode(data).decode(), "encoding": "base64"}
        return gh("POST", f"repos/{repo}/git/blobs", body)["sha"]

    new_tree = gh(
        "POST",
        f"repos/{repo}/git/trees",
        {"base_tree": tree, "tree": tree_entries(Path(root), files, blob)},
    )
    name, email = author.split("|", 1)
    commit = gh(
        "POST",
        f"repos/{repo}/git/commits",
        {
            "message": message,
            "tree": new_tree["sha"],
            "parents": [head],
            "author": {"name": name, "email": email},
        },
    )
    gh(
        "POST",
        f"repos/{repo}/git/refs",
        {"ref": f"refs/heads/{branch}", "sha": commit["sha"]},
    )
    return {"base": head, "commit": commit["sha"], "branch": branch}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m scripts._ops.publish")
    for name in ("repo", "base", "branch", "root", "message_file", "author"):
        ap.add_argument(name)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--expect-base")
    a = ap.parse_args(argv)
    msg_path = Path(a.message_file)
    message = msg_path.read_text()  # stx-allow: STX-IO017
    res = publish(
        a.repo, a.base, a.branch, a.root, message, a.author, a.files, a.expect_base
    )
    print(json.dumps(res))  # stx-allow: STX-IO006
    return 0


if __name__ == "__main__":
    sys.exit(main())
