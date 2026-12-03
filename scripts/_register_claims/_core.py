"""Paths, summary loading, clew session resolution, and the claim registrar.

Everything here was lifted verbatim in behaviour from register_claims.py; the
only structural change is that the module-level PROJECT_ROOT / DATA_DIR /
PAPER globals became an explicit ``Ctx`` passed down, so callers (including
tests) can point the run at a different tree without monkeypatching globals.
"""

import hashlib
import json
import os
from dataclasses import dataclass, field

from scitex_clew import get_db


@dataclass(frozen=True)
class Ctx:
    """Where this run reads and writes."""

    project_root: str

    @property
    def data_dir(self):
        return os.path.join(self.project_root, "data")

    @property
    def paper(self):
        return os.path.join(self.project_root, "paper")

    @property
    def claims_json(self):
        return os.path.join(self.paper, "00_shared", "claims.json")

    @property
    def claims_rendered(self):
        return os.path.join(self.paper, "00_shared", "claims_rendered.tex")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8_192), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_json(path):
    with open(path) as f:  # stx-allow: STX-IO006
        return json.load(f)  # stx-allow: STX-IO006


def read_summary(path, exp_name, load=None):
    """Load one evidence file, or (None, None, None) with a SKIP notice.

    The single read path for every experiment. `json` (or the spec's own plain
    loader) rather than stx.io is deliberate: this is the claims REGISTRAR, and
    routing its own reads through a provenance-recording loader would write run
    records into the very store whose claims it is registering.
    """
    if not os.path.isfile(path):
        print(f"  [SKIP] {exp_name}: no evidence file at {path}")
        return None, None, None
    summary = (load or _load_json)(path)
    return summary, path, sha256_file(path)


def hash_matches(recorded, full_sha256):
    """True if clew's recorded hash identifies these exact bytes.

    clew stores a TRUNCATED hash (32 hex chars); sha256_file() returns 64.
    A plain `==` is therefore always False, which silently makes every real
    provenance link look absent. Compare on the recorded prefix length.
    """
    if not recorded:
        return False
    return full_sha256[: len(recorded)] == recorded


def resolve_producing_session(summary_path, summary_hash):
    """Return the clew session that produced THESE bytes, else None.

    clew keys its DB on ABSOLUTE paths; the relative form finds nothing.
    A file may have several recorded producers (re-runs), so the authoritative
    one is the session whose recorded hash matches the bytes we are claiming
    from. If that is ambiguous or absent we return None rather than guess --
    a fabricated provenance link is worse than an admitted missing one.
    """
    abs_path = os.path.abspath(summary_path)
    # Producers only: a later run that READ the same bytes (Fig. 1's plotting
    # session reads slice_counts.csv) records the same hash as an input, and
    # counting it would make every such claim ambiguous, hence unlinked.
    candidates = get_db().find_session_by_file(abs_path, role="output") or []
    matches = [
        sid
        for sid in candidates
        if hash_matches(get_db().get_file_hashes(sid).get(abs_path), summary_hash)
    ]
    if len(matches) == 1:
        return matches[0]
    if not candidates:
        return None  # nothing ever recorded producing this file
    return None  # producers recorded, but none match these bytes (stale/regenerated)


@dataclass
class Registrar:
    """Mints manuscript claims and records which ones got a producing session."""

    ctx: Ctx
    writer: object
    linked: dict = field(default_factory=dict)
    unlinked: dict = field(default_factory=dict)
    # evidence file (repo-relative) -> declared producing script, or None
    producers: dict = field(default_factory=dict)

    def add(
        self,
        claim_id,
        claim_type,
        value,
        context,
        summary_path,
        summary_hash,
        exp_name,
        source_keys=None,
    ):
        """Bind experiment name into context for traceability, then register.

        ``source_keys`` locates the value inside the evidence file; writer
        refuses a claim that already disagrees with the located value."""
        session_id = resolve_producing_session(summary_path, summary_hash)
        target = self.linked if session_id else self.unlinked
        target[claim_id] = session_id or os.path.relpath(
            summary_path, self.ctx.project_root
        )
        located = {"source_keys": source_keys} if source_keys else {}
        result = self.writer.claim.add(
            project_dir=self.ctx.paper,
            claim_id=claim_id,
            claim_type=claim_type,
            value=value,
            context=f"[{exp_name}] {context}",
            session_id=session_id,
            output_file=os.path.relpath(summary_path, self.ctx.project_root),
            output_hash=summary_hash,
            test=exp_name,
            **located,
        )
        if located and not (isinstance(result, dict) and result.get("success")):
            # A located claim that writer refused disagrees with its source;
            # never let that pass as registered.
            raise RuntimeError(f"claim {claim_id!r} was not registered: {result}")

    def run_spec(self, spec):
        """Mint every claim of one ExperimentSpec. Returns the count minted."""
        path = (
            spec.path_of(self.ctx)
            if spec.path_of
            else os.path.join(self.ctx.data_dir, spec.name, "summary.json")
        )
        summary, path, digest = read_summary(path, spec.name, spec.load)
        if summary is None:
            return 0
        self.producers[os.path.relpath(path, self.ctx.project_root)] = spec.producer
        for claim in spec.claims:
            self.add(
                claim.claim_id,
                claim.claim_type,
                claim.value(summary),
                claim.context_for(summary),
                path,
                digest,
                spec.test_label,
                source_keys=claim.source_keys,
            )
        n = len(spec.claims)
        print(f"  [OK] {spec.test_label}: {n} claim{'s' if n != 1 else ''}")
        return n


# EOF
