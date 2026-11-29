"""Derived totals the paper quotes, computed from the result files.

Writes validation_study/results/paper_totals.json:
  tms_events_total        events summed over the four TMS-XC graphs (seed 61)
  tms_explicit_matches    events on which the explicit encoding matched the oracle
  sup_claim_events        claim-events in SUP (invalidated + still supported)
  sup_invalidated / sup_supported

Usage (repository root): python -m validation_study.analysis.paper_totals
"""

import json
from pathlib import Path

RES = Path(__file__).resolve().parents[1] / "results"


def main() -> int:
    tms = json.loads((RES / "tms_crosscheck.json").read_text())
    sup = json.loads((RES / "sup_reg.json").read_text())["sup"]["overall"]["rl_explicit"]
    tallies = [g["tallies"] for g in tms["graphs"].values()]
    out = {
        "tms_seed": tms["seed"],
        "tms_events_total": sum(t["events"] for t in tallies),
        "tms_explicit_matches": sum(t["rl_explicit"] for t in tallies),
        "tms_jtms_matches": sum(t["jtms"] for t in tallies),
        "tms_atms_matches": sum(t["atms"] for t in tallies),
        "sup_invalidated": sup["dead"],
        "sup_supported": sup["live"],
        "sup_claim_events": sup["dead"] + sup["live"],
    }
    (RES / "paper_totals.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
