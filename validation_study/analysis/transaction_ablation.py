"""Ablation of the journaled revision transaction (2026-11-29).

Same fault schedule as check 5 of transaction_fault_injection.py: one evidence
record supports ten single-path claims, so superseding it changes 11 files;
a write failure is injected at each position 1..11.

  transaction  apply_evidence_revision (journal, pre-images, validation, rollback)
  ablated      the same planned changes (plan_evidence_revision) written
               directly, file by file in the same order, each file still
               replaced atomically, but with no journal, no pre-images and
               no rollback

Per trial we record: files left changed, whether the workspace equals its
pre-revision state, whether the stored claim statuses contradict the evidence
(validator status-drift findings, RL310), whether a later revision call can
restore anything, and whether a second attempt of the same revision then
succeeds.

Usage (repository root): python -m validation_study.analysis.transaction_ablation
"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import researchledger.revision as rev  # noqa: E402
from researchledger import codes  # noqa: E402
from researchledger.atomic import atomic_write_text  # noqa: E402
from researchledger.models import Claim, Evidence, load_claims, load_evidence  # noqa: E402
from researchledger.revision import (  # noqa: E402
    apply_evidence_revision,
    plan_evidence_revision,
    recover_incomplete_revisions,
)
from researchledger.validator import validate  # noqa: E402
from researchledger.workspace import init_workspace  # noqa: E402

OUT = ROOT / "validation_study" / "results" / "transaction_ablation.json"
N_CLAIMS = 10
UPDATE = {"E001": "superseded"}


def digest(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def fixture(root: Path):
    ws = init_workspace(root)
    cids = [f"C{i:03d}" for i in range(1, N_CLAIMS + 1)]
    e = Evidence(id="E001", path=ws.evidence_dir / "E001.md", schema_version="2.0", name="E001",
                 status="verified", source_kind="observation", supports=cids, body="# E001\n")
    e.path.write_text(e.render(), encoding="utf-8")
    for cid in cids:
        c = Claim(id=cid, path=ws.claims_dir / f"{cid}.md", schema_version="2.0", name=cid,
                  status="supported", evidence=["E001"], body=f"## Statement\n{cid}\n")
        c.path.write_text(c.render(), encoding="utf-8")
    paths = [ws.evidence_dir / "E001.md", *[ws.claims_dir / f"{c}.md" for c in cids]]
    return ws, paths


def ablated_apply(ws, updates, fail_at):
    """Planned changes written directly, without journal or rollback."""
    plan = plan_evidence_revision(ws, updates)
    evidence, claims = load_evidence(ws), load_claims(ws)
    for ch in plan.evidence_changes:
        evidence[ch.entity_id].status = ch.after
    for ch in plan.claim_changes:
        claims[ch.entity_id].status = ch.after
    writes = {}
    for ch in plan.evidence_changes:
        o = evidence[ch.entity_id]
        writes[o.path] = o.render()
    for ch in plan.claim_changes:
        o = claims[ch.entity_id]
        writes[o.path] = o.render()
    for n, path in enumerate(sorted(writes, key=lambda p: str(p.relative_to(ws.root)).replace("\\", "/")), 1):
        if n == fail_at:
            raise OSError(f"injected write failure at position {fail_at}")
        atomic_write_text(path, writes[path])


def transactional_apply(ws, updates, fail_at):
    original = rev.atomic_write_text
    state = {"n": 0, "raised": False}

    def flaky(path, text, **kw):
        if "research" in Path(path).parts and not state["raised"]:
            state["n"] += 1
            if state["n"] == fail_at:
                state["raised"] = True
                raise OSError(f"injected write failure at position {fail_at}")
        return original(path, text, **kw)

    rev.atomic_write_text = flaky
    try:
        apply_evidence_revision(ws, updates, reason=f"fail-at-{fail_at}")
    finally:
        rev.atomic_write_text = original


def trial(arm, fail_at):
    with tempfile.TemporaryDirectory() as td:
        ws, paths = fixture(Path(td))
        before = {str(p): digest(p) for p in paths}
        failed = False
        try:
            (transactional_apply if arm == "transaction" else ablated_apply)(ws, UPDATE, fail_at)
        except OSError:
            failed = True
        after = {str(p): digest(p) for p in paths}
        changed = sum(before[k] != after[k] for k in before)
        res = validate(ws)
        drift = sum(1 for i in res.warnings + res.errors if i.code == codes.RL310_STATUS_DRIFT)
        errors = len(res.errors)
        recovered = recover_incomplete_revisions(ws)
        restored_by_recovery = {str(p): digest(p) for p in paths} == before
        # A second attempt of the same revision, now without any fault.
        try:
            apply_evidence_revision(ws, UPDATE, reason="retry")
            retry = "committed"
        except Exception as exc:  # noqa: BLE001
            retry = f"refused: {exc.__class__.__name__}"
        final_ev = load_evidence(ws)["E001"].status
        final_claims = sorted({c.status for c in load_claims(ws).values()})
        return {"arm": arm, "fail_at": fail_at, "raised": failed, "files_changed": changed,
                "unchanged": changed == 0, "status_drift_findings": drift, "validation_errors": errors,
                "consistent": drift == 0 and errors == 0, "journals_recovered": len(recovered),
                "restored_by_recovery": restored_by_recovery, "retry": retry,
                "final_evidence_status": final_ev, "final_claim_statuses": final_claims}


def main() -> int:
    rows = [trial(arm, k) for arm in ("transaction", "ablated") for k in range(1, N_CLAIMS + 2)]
    summary = {}
    for arm in ("transaction", "ablated"):
        r = [x for x in rows if x["arm"] == arm]
        summary[arm] = {
            "trials": len(r),
            "unchanged_after_failure": sum(x["unchanged"] for x in r),
            "partial_writes": sum(not x["unchanged"] for x in r),
            "inconsistent_after_failure": sum(not x["consistent"] for x in r),
            "max_files_changed": max(x["files_changed"] for x in r),
            "status_drift_findings_total": sum(x["status_drift_findings"] for x in r),
            "retry_committed": sum(x["retry"] == "committed" for x in r),
        }
    OUT.write_text(json.dumps({"n_files": N_CLAIMS + 1, "summary": summary, "trials": rows}, indent=2),
                   encoding="utf-8")
    print(json.dumps(summary, indent=2))
    for x in rows:
        print(f"{x['arm']:<12}{x['fail_at']:>3}  changed={x['files_changed']:>2}  drift={x['status_drift_findings']:>2}  "
              f"errors={x['validation_errors']}  retry={x['retry']:<22} final E001={x['final_evidence_status']} claims={x['final_claim_statuses']}")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
