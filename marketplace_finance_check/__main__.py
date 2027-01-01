"""Run python -m marketplace_finance_check --help."""
import argparse
import json
import sys
from pathlib import Path
from .core import audit_ozon, audit_wb, iso_day, money


def read_json(path):
    # Parse JSON decimals without passing through binary floating point.
    from decimal import Decimal
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), parse_float=Decimal)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Offline marketplace finance checks")
    parser.add_argument("--tolerance", default="0.02", help="absolute monetary tolerance (default 0.02)")
    sub = parser.add_subparsers(dest="market", required=True)
    ozone = sub.add_parser("ozon", help="normalized single-unit Ozon sale lines")
    ozone.add_argument("rows")
    wb = sub.add_parser("wb", help="WB weekly report list and details")
    wb.add_argument("summaries")
    wb.add_argument("details")
    wb.add_argument("--from", dest="start", required=True)
    wb.add_argument("--to", dest="end", required=True)
    wb.add_argument("--terminal-204", action="store_true", help="attest successful terminal 204 for all exports")
    args = parser.parse_args(argv)
    tolerance = money(args.tolerance)
    if tolerance is None or tolerance < 0:
        parser.error("tolerance must be a finite nonnegative decimal")
    try:
        if args.market == "ozon":
            result = audit_ozon(read_json(args.rows), tolerance)
            counts = result["counts"]
            issues = len(result["rows"]) == 0 or any(v and not k.endswith("_match") for k, v in counts.items())
        else:
            start, end = iso_day(args.start), iso_day(args.end)
            if start is None or end is None or start > end:
                raise ValueError("use valid YYYY-MM-DD inclusive dates")
            result = audit_wb(read_json(args.summaries), read_json(args.details), start, end,
                              args.terminal_204, tolerance)
            issues = result["status"] == "needs_review"
        print(json.dumps(result, indent=2, ensure_ascii=False, default=str))
        return 2 if issues else 0
    except (OSError, ValueError, TypeError) as exc:
        print("Input error: " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
