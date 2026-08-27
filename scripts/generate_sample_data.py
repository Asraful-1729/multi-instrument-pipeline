#!/usr/bin/env python3
"""Generates synthetic, deterministic instrument exports for all four
connectors (BUILD_PLAN task 6.1).

Replaces the original plan's "redact real data" approach with "never have
real data in the repo to begin with" — simpler and provably safe. Every
file here is hardcoded, fixed content (no RNG, no current-date/time), so
running this script twice produces byte-identical output. That determinism
also makes the deliberately-included edge cases reliable fixtures for
`make demo`'s data-quality report and the cross-instrument join's
unmatched report:

- Every connector gets at least one malformed row that its parser
  dead-letters (per its own documented malformed-input behavior), so the
  demo's data-quality report always has something real to show.
- plate_reader and qpcr share `DEMO_RUN_DATE` and wells A1-A6, so most of
  the cross-instrument join's rows actually match. Well A7/A8
  (plate_reader only) and well H12 (qpcr only, sample "S-MISMATCH") are
  the intentional, task-4.4-style mismatch cases the join's unmatched
  report should surface.

Usage: python scripts/generate_sample_data.py [--out-dir data/raw]
"""

from __future__ import annotations

import argparse
from pathlib import Path

DEMO_RUN_DATE = "2026-01-15"


def _plate_reader_csv() -> str:
    lines = ["well_id,absorbance,wavelength,timestamp,operator,method,instrument,run_date"]
    # A1-A6: shared with qpcr below, for real cross-instrument matches.
    # A7-A8: plate_reader only, for the join's unmatched-report (plate_reader side).
    absorbances = [0.412, 0.398, 0.551, 0.087, 0.623, 0.445, 0.512, 0.077]
    for i, absorbance in enumerate(absorbances, start=1):
        lines.append(
            f"A{i},{absorbance},450,{DEMO_RUN_DATE}T09:00:00,jsmith,endpoint,"
            f"BioTek Synergy H1,{DEMO_RUN_DATE}"
        )
    # Malformed: dead-lettered, never crash the batch (connectors/plate_reader).
    lines.append(
        f"B1,not-a-number,450,{DEMO_RUN_DATE}T09:05:00,jsmith,endpoint,"
        f"BioTek Synergy H1,{DEMO_RUN_DATE}"
    )
    lines.append(f"B2,0.301,450,not-a-timestamp,jsmith,endpoint,BioTek Synergy H1,{DEMO_RUN_DATE}")
    # Duplicate well_id: both rows kept, flagged in dead-letters for review
    # (a legitimately re-read well, not an error).
    lines.append(
        f"A1,0.409,450,{DEMO_RUN_DATE}T09:10:00,jsmith,endpoint,BioTek Synergy H1,{DEMO_RUN_DATE}"
    )
    return "\n".join(lines) + "\n"


def _qpcr_csv() -> str:
    lines = ["sample_id,ct,target,well_position,operator,method,instrument,run_date"]
    # A1-A6: matches plate_reader's A1-A6. Two targets per well: a
    # housekeeping gene (always amplifies) and a test gene (some rows show
    # no amplification — a valid, distinct outcome, not an error).
    no_amplification_wells = {"A3", "A6"}
    for i in range(1, 7):
        well = f"A{i}"
        sample = f"S{i}"
        lines.append(
            f"{sample},{18.2 + i * 0.3:.1f},GAPDH,{well},jsmith,sybr,QuantStudio5,{DEMO_RUN_DATE}"
        )
        test_gene_ct = "" if well in no_amplification_wells else f"{24.5 + i * 0.4:.1f}"
        lines.append(
            f"{sample},{test_gene_ct},TP53,{well},jsmith,sybr,QuantStudio5,{DEMO_RUN_DATE}"
        )
    # Intentional join mismatch (task 4.4): a well qpcr measured that
    # plate_reader never read.
    lines.append(f"S-MISMATCH,21.0,GAPDH,H12,jsmith,sybr,QuantStudio5,{DEMO_RUN_DATE}")
    # Malformed: dead-lettered (connectors/qpcr).
    lines.append(f"S-BADCT,not-numeric,GAPDH,A2,jsmith,sybr,QuantStudio5,{DEMO_RUN_DATE}")
    lines.append(f"S-NOTARGET,20.1,,A4,jsmith,sybr,QuantStudio5,{DEMO_RUN_DATE}")
    # Plate-layout mismatch: sample_id present, well_position empty — still
    # emitted as a record, but flagged in dead-letters for review.
    lines.append(f"S-NOWELL,19.8,GAPDH,,jsmith,sybr,QuantStudio5,{DEMO_RUN_DATE}")
    return "\n".join(lines) + "\n"


def _hplc_report() -> str:
    return f"""Date: {DEMO_RUN_DATE}
Operator: jsmith
Method: gradient-30min
Instrument: Agilent 1260 Infinity II

Peak RetTime Area Area% Height
1 2.14 154032 38.2 28104
2 3.87 201455 50.1 35220
3 5.02 46312 11.5 8890
4 6.41 abc 3200 0.8 610
Total: 4 peaks
End of Report
"""


def _flow_cytometry_export() -> str:
    return f"""Date: {DEMO_RUN_DATE}
Operator: jsmith
Method: lymphocyte-panel-1
Instrument: BD FACSCanto II

## Channels
Channel: FSC-A
  voltage: 250
Channel: SSC-A
  voltage: 300
Channel: FITC-A
  voltage: 420
  target: CD3

Event FSC-A SSC-A FITC-A
1 52000 31000 1180
2 48500 29800 950
3 61200 33500 2340
4 abc 30100 1050
Total: 4 events
End of Export
"""


def generate(out_dir: Path) -> list[Path]:
    """Write every connector's sample file under out_dir/<connector>/.
    Returns the list of paths written."""
    files = {
        out_dir / "plate_reader" / "plate_reader_run1.csv": _plate_reader_csv(),
        out_dir / "qpcr" / "qpcr_run1.csv": _qpcr_csv(),
        out_dir / "hplc" / "hplc_run1.txt": _hplc_report(),
        out_dir / "flow_cytometry" / "flow_run1.txt": _flow_cytometry_export(),
    }
    written: list[Path] = []
    for path, content in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        written.append(path)
    return written


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("data/raw"),
        help="Directory to write <connector>/<file> sample exports into (default: data/raw).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)

    written = generate(args.out_dir)
    for path in written:
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
