#!/usr/bin/env python3
"""leadlog — a tiny lead-source tracker for small businesses.

Dashboards under-report. The person who answers the phone knows the truth.
leadlog makes it effortless to capture that truth — one quick line per
call/text — and turns it into a monthly report: where your customers
actually come from, what booked, and what each source is worth.

Zero dependencies. Data lives in a plain CSV you own (leads.csv).

Usage:
    python3 leadlog.py add --source "Facebook ad" --booked yes --value 450
    python3 leadlog.py add --source "Google search" --booked no
    python3 leadlog.py report              # current month
    python3 leadlog.py report --month 2026-10
"""

import argparse
import csv
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

CSV_FILE = Path(__file__).with_name("leads.csv")
FIELDS = ["date", "source", "booked", "value", "note"]


def ensure_file():
    if not CSV_FILE.exists():
        with CSV_FILE.open("w", newline="") as f:
            csv.DictWriter(f, fieldnames=FIELDS).writeheader()


def cmd_add(args):
    ensure_file()
    value = ""
    if args.value is not None:
        try:
            value = f"{float(args.value):.2f}"
        except ValueError:
            sys.exit("--value must be a number, e.g. --value 450")
    row = {
        "date": date.today().isoformat(),
        "source": args.source.strip(),
        "booked": "yes" if args.booked == "yes" else "no",
        "value": value,
        "note": args.note or "",
    }
    with CSV_FILE.open("a", newline="") as f:
        csv.DictWriter(f, fieldnames=FIELDS).writerow(row)
    booked_txt = "booked" if row["booked"] == "yes" else "not booked"
    print(f"Logged: {row['source']} — {booked_txt} ({row['date']})")


def read_rows(month=None):
    ensure_file()
    with CSV_FILE.open(newline="") as f:
        rows = list(csv.DictReader(f))
    if month:
        rows = [r for r in rows if r["date"].startswith(month)]
    return rows


def cmd_report(args):
    month = args.month or date.today().strftime("%Y-%m")
    rows = read_rows(month)
    if not rows:
        print(f"No leads logged for {month} yet.")
        return
    by_source = defaultdict(lambda: {"leads": 0, "booked": 0, "value": 0.0})
    for r in rows:
        s = by_source[r["source"]]
        s["leads"] += 1
        if r["booked"] == "yes":
            s["booked"] += 1
            if r["value"]:
                s["value"] += float(r["value"])
    total_leads = sum(s["leads"] for s in by_source.values())
    total_booked = sum(s["booked"] for s in by_source.values())
    total_value = sum(s["value"] for s in by_source.values())

    print(f"\nLead report — {month}")
    print(f"{'Source':<24} {'Leads':>6} {'Booked':>7} {'Booked $':>10}")
    print("-" * 50)
    for source, s in sorted(by_source.items(), key=lambda kv: -kv[1]["booked"]):
        print(f"{source:<24} {s['leads']:>6} {s['booked']:>7} {s['value']:>10.2f}")
    print("-" * 50)
    print(f"{'TOTAL':<24} {total_leads:>6} {total_booked:>7} {total_value:>10.2f}")
    if total_leads:
        rate = 100.0 * total_booked / total_leads
        print(f"Booking rate: {rate:.0f}%  ({total_booked} of {total_leads} leads)")
    print("\nCompare this with what your ad dashboard claims. The phone log wins.")


def main():
    p = argparse.ArgumentParser(description="Tiny lead-source tracker.")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add", help="Log one lead (one call/text).")
    a.add_argument("--source", required=True,
                   help='Where they found you, e.g. "Facebook ad", "Google", "Referral"')
    a.add_argument("--booked", choices=["yes", "no"], default="no",
                   help="Did it turn into a booked job? (default: no)")
    a.add_argument("--value", help="Job value in dollars, if booked (optional)")
    a.add_argument("--note", help="Any note — name, job type, neighborhood (optional)")
    a.set_defaults(func=cmd_add)

    r = sub.add_parser("report", help="Monthly report by source.")
    r.add_argument("--month", help="YYYY-MM (default: current month)")
    r.set_defaults(func=cmd_report)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
