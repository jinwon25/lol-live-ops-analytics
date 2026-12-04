"""Run the EUN/KR backfill Parquet/CSV mart pipeline or inspect publication status."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pipeline.backfill import run_backfill_pipeline, status


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--batch-date', help='Snapshot batch date in YYYY-MM-DD format.')
    parser.add_argument('--work-dir', type=Path, default=ROOT / '.local/pipeline/backfill')
    parser.add_argument(
        '--export-path',
        type=Path,
        default=ROOT / '.local/exports/backfill_participants.pkl.gz',
    )
    parser.add_argument('--catalogue', type=Path, default=ROOT / 'service/data/catalogue.json')
    parser.add_argument(
        '--refresh-snapshot',
        action='store_true',
        help='Explicitly refresh snapshot inputs and code version for the given batch date.',
    )
    parser.add_argument('--status', action='store_true', help='Inspect latest publication and recent stage runs.')
    args = parser.parse_args()

    if args.status:
        result = status(args.work_dir)
    else:
        if not args.batch_date:
            parser.error('--batch-date is required unless --status is set.')
        result = run_backfill_pipeline(
            args.export_path,
            args.catalogue,
            args.work_dir,
            args.batch_date,
            refresh=args.refresh_snapshot,
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
