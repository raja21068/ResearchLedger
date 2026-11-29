"""Comparison rules on the 13 tracked historical trajectories (2026-11-29).

Replays each trajectory's committed revision journals and evaluates, at every
checkpoint, whether claim C001 is live under:

  oracle        independent evaluation of the registered relations
                (`tms_crosscheck.oracle_live`; imports no ledger code)
  ledger        the claim status the ledger actually stored
  no_state      claim keeps its initial status forever
  reachability  claim invalid if ANY cited evidence is not live
  flat_edges    claim live if ANY cited evidence is live

Checkpoints, rebuilt from the journals (transactions change status fields
only, so a transaction's claim pre-image gives the claim's evidence list both
before and after it):
  1 old_verified       after the old output is verified
  2 old_superseded     after the historical revision supersedes it
  3 replacement_added  replacement attached, not yet verified
  4 replacement_verified

Counts per system: escape (oracle dead, system live) and false invalidation
(oracle live, system dead), summed over cases.

Every claim in these 13 cases has only single-record sufficient paths, so the
cases do not exercise conjunctions; flat edges are expected to coincide with
support sets here.

Usage (repository root; needs the workspaces written by
`validation_study/trajectory_runner.py`, which are not committed):
  python -m validation_study.analysis.historical_baselines
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from validation_study.analysis.tms_crosscheck import oracle_live  # noqa: E402

WS = ROOT / "validation_study" / "tracked_trajectory_workspaces"
OUT = ROOT / "validation_study" / "results" / "historical_baselines.json"
LIVE_EVIDENCE = {"observed", "checked", "verified"}
LIVE_CLAIM = {"supported", "provisional", "mixed"}
SYSTEMS = ("ledger", "no_state", "reachability", "flat_edges")


def front_matter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    return yaml.safe_load(text.split("---", 2)[1])


def relations(claim_fm: dict, cid: str) -> list[tuple]:
    rels = []
    grouped = set()
    for gi, group in enumerate(claim_fm.get("support_sets") or []):
        for e in group:
            grouped.add(e)
            rels.append((e, cid, "member", f"g{gi}"))
    for e in claim_fm.get("evidence") or []:
        if e not in grouped:
            rels.append((e, cid, "supports", None))
    req = claim_fm.get("required_evidence")
    for e in ([] if not req else [x.strip() for x in str(req).replace("|", ",").split(",") if x.strip()]):
        rels.append((e, cid, "requires", None))
    return rels


def journal(case_dir: Path) -> list[dict]:
    txs = []
    for tx in (case_dir / ".researchledger" / "revisions").iterdir():
        m = json.loads((tx / "manifest.json").read_text(encoding="utf-8"))
        if m.get("phase") != "committed":
            continue
        pre = tx / "before" / "research" / "claims" / "C001.md"
        m["claim_pre"] = front_matter(pre) if pre.exists() else None
        txs.append(m)
    return sorted(txs, key=lambda m: m["committed_at"])


def checkpoints(case_dir: Path) -> list[dict]:
    txs = journal(case_dir)
    by_reason = {}
    for m in txs:
        r = m["reason"]
        key = ("freeze" if r.startswith("freeze") else "verify" if r.startswith("verify")
               else "supersede" if r.startswith("historical revision") else r)
        by_reason[key] = m
    freeze, supersede, verify = by_reason["freeze"], by_reason["supersede"], by_reason["verify"]

    def after(m):
        return {c["entity_id"]: c["after"] for c in m["plan"]["evidence_changes"]}

    def before(m):
        return {c["entity_id"]: c["before"] for c in m["plan"]["evidence_changes"]}

    def claim_after(m):
        ch = [c for c in m["plan"]["claim_changes"] if c["entity_id"] == "C001"]
        return ch[0]["after"] if ch else m["claim_pre"]["status"]

    status = {}
    status.update(after(freeze))
    cps = [{"name": "old_verified", "claim": freeze["claim_pre"], "evidence": dict(status),
            "stored": claim_after(freeze)}]
    status.update(after(supersede))
    cps.append({"name": "old_superseded", "claim": supersede["claim_pre"], "evidence": dict(status),
                "stored": claim_after(supersede)})
    status.update(before(verify))
    cps.append({"name": "replacement_added", "claim": verify["claim_pre"], "evidence": dict(status),
                "stored": verify["claim_pre"]["status"]})
    status.update(after(verify))
    cps.append({"name": "replacement_verified", "claim": verify["claim_pre"], "evidence": dict(status),
                "stored": claim_after(verify)})
    return cps


def evaluate(case_dir: Path) -> dict:
    cps = checkpoints(case_dir)
    initial = cps[0]["stored"] in LIVE_CLAIM
    rows = []
    for cp in cps:
        rels = relations(cp["claim"], "C001")
        ev = {e: s for e, s in cp["evidence"].items()}
        for e, _c, _k, _g in rels:
            ev.setdefault(e, "proposed")
        oracle_status = {e: ("verified" if s in LIVE_EVIDENCE else "invalidated") for e, s in ev.items()}
        truth = oracle_live(rels, ["C001"], oracle_status)["C001"]
        cited = [e for e, _c, _k, _g in rels]
        live = {e for e, s in ev.items() if s in LIVE_EVIDENCE}
        got = {
            "ledger": cp["stored"] in LIVE_CLAIM,
            "no_state": initial,
            "reachability": bool(cited) and all(e in live for e in cited),
            "flat_edges": any(e in live for e in cited),
        }
        rows.append({"checkpoint": cp["name"], "cited": cited, "evidence": ev, "stored": cp["stored"],
                     "truth": truth, "systems": got})
    return {"case": case_dir.name, "checkpoints": rows}


def main() -> int:
    cases = [evaluate(d) for d in sorted(WS.iterdir()) if d.is_dir()]
    summary = {s: {"escape": 0, "false_invalidation": 0, "dead": 0, "live": 0, "correct": 0, "total": 0}
               for s in SYSTEMS}
    per_cp = {}
    for c in cases:
        for r in c["checkpoints"]:
            pc = per_cp.setdefault(r["checkpoint"], {s: 0 for s in SYSTEMS})
            for s in SYSTEMS:
                t, g = r["truth"], r["systems"][s]
                d = summary[s]
                d["total"] += 1
                d["correct"] += int(t == g)
                pc[s] += int(t == g)
                if t:
                    d["live"] += 1
                    d["false_invalidation"] += int(not g)
                else:
                    d["dead"] += 1
                    d["escape"] += int(g)
    structure = sorted({len(set(r["cited"])) for c in cases for r in c["checkpoints"]})
    result = {"n_cases": len(cases), "checkpoints_per_case": 4, "summary": summary,
              "correct_by_checkpoint": per_cp, "cited_evidence_counts": structure, "cases": cases}
    OUT.write_text(json.dumps(result, indent=2), encoding="utf-8")

    print(f"{len(cases)} historical trajectories x 4 checkpoints")
    print(f"{'system':<14}{'correct':>9}{'escape':>9}{'false inv.':>12}")
    for s in SYSTEMS:
        d = summary[s]
        print(f"{s:<14}{d['correct']:>5}/{d['total']:<3}{d['escape']:>5}/{d['dead']:<3}{d['false_invalidation']:>7}/{d['live']}")
    print("correct by checkpoint:", json.dumps(per_cp))
    print("cited-evidence counts per claim:", structure)
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
