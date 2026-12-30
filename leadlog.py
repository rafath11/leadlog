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
import errno
import os
import sys
import time
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

CSV_FILE = Path(__file__).with_name("leads.csv")
LOCK_FILE = CSV_FILE.with_name(".leads.csv.lock")
FIELDS = ["date", "source", "booked", "value", "note"]
LOCK_TIMEOUT_SECONDS = 10.0
LOCK_RETRY_SECONDS = 0.05


def fail(message):
    print(f"Error: {message}", file=sys.stderr)
    raise SystemExit(1)


class CSVFileLock:
    """Cross-process lock for the local CSV file.

    Uses the lock file as an atomic mutual-exclusion primitive. It works on
    platforms supporting O_CREAT | O_EXCL and leaves no stale-lock ambiguity:
    stale locks are removed only if they are older than the timeout period.
    """

    def __init__(self, timeout=LOCK_TIMEOUT_SECONDS):
        self.timeout = timeout
        self.acquired = False

    def __enter__(self):
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                fd = os.open(
                    LOCK_FILE,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                    0o600,
                )
                os.close(fd)
                self.acquired = True
                return self
            except FileExistsError:
                try:
                    age = time.time() - LOCK_FILE.stat().st_mtime
                    if age > self.timeout:
                        try:
                            LOCK_FILE.unlink()
                            continue
                        except (FileNotFoundError, PermissionError):
                            pass
                except FileNotFoundError:
                    continue
                except PermissionError:
                    pass

                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    fail(
                        f"Could not lock {CSV_FILE.name}: another process is using it"
                    )
                time.sleep(min(LOCK_RETRY_SECONDS, remaining))

    def __exit__(self, exc_type, exc_value, traceback):
        if self.acquired:
            try:
                LOCK_FILE.unlink()
            except FileNotFoundError:
                pass
            except OSError as exc:
                if exc.errno not in (errno.ENOENT, errno.EACCES):
                    fail(f"Could not remove lock file {LOCK_FILE.name}: {exc}")
        return False


def ensure_file():
    if not CSV_FILE.exists():
        CSV_FILE.touch(mode=0o600)
        with CSV_FILE.open("w", newline="", encoding="utf-8") as f:
            csv.DictWriter(f, fieldnames=FIELDS).writeheader()


def parse_value(raw_value):
    if raw_value is None or raw_value.strip() == "":
        return None
    try:
        value = Decimal(raw_value.strip())
    except InvalidOperation:
        fail(f"Invalid job value in {CSV_FILE.name}: {raw_value!r}")
    if not value.is_finite():
        fail(f"Invalid job value in {CSV_FILE.name}: {raw_value!r}")
    if value < 0:
        fail(f"Job value cannot be negative in {CSV_FILE.name}: {raw_value!r}")
    try:
        return value.quantize(Decimal("0.01"))
    except InvalidOperation:
        fail(f"Invalid job value in {CSV_FILE.name}: {raw_value!r}")


def cmd_add(args):
    ensure_file()
    if args.value is None:
        value = ""
    else:
        parsed_value = parse_value(args.value)
        if parsed_value is None:
            fail("--value must be a number, e.g. --value 450")
        if args.booked != "yes":
            fail("--value can only be used when --booked is yes")
        value = format(parsed_value, ".2f")

    row = {
        "date": date.today().isoformat(),
        "source": args.source.strip(),
        "booked": "yes" if args.booked == "yes" else "no",
        "value": value,
        "note": args.note or "",
    }
    if not row["source"]:
        fail("--source cannot be empty")

    with CSVFileLock():
        ensure_file()

        # Re-read under the lock and append through a temporary file. Reading
        # and writing by header name preserves manually reordered columns and
        # prevents existing values from being shifted into the wrong field.
        try:
            with CSV_FILE.open("r", newline="", encoding="utf-8") as source:
                reader = csv.DictReader(source)
                header = reader.fieldnames
                if header is None:
                    records = []
                else:
                    records = list(reader)
        except (OSError, csv.Error, UnicodeDecodeError) as exc:
            fail(f"Could not read {CSV_FILE.name}: {exc}")

        if header is None:
            header = FIELDS
        else:
            missing_fields = [field for field in FIELDS if field not in header]
            if missing_fields:
                fail(
                    f"{CSV_FILE.name} is missing required column(s): "
                    + ", ".join(missing_fields)
                )
            duplicate_fields = [
                field for field in set(header)
                if header.count(field) > 1
            ]
            if duplicate_fields:
                fail(
                    f"{CSV_FILE.name} has duplicate column(s): "
                    + ", ".join(sorted(duplicate_fields))
                )

        temporary_file = CSV_FILE.with_name(f".{CSV_FILE.name}.tmp")
        try:
            with temporary_file.open("w", newline="", encoding="utf-8") as target:
                writer = csv.DictWriter(
                    target,
                    fieldnames=header,
                    extrasaction="ignore",
                )
                writer.writeheader()
                for existing_record in records:
                    writer.writerow(existing_record)
                writer.writerow(row)
                target.flush()
                os.fsync(target.fileno())
            os.replace(temporary_file, CSV_FILE)
        except (OSError, csv.Error) as exc:
            try:
                temporary_file.unlink()
            except FileNotFoundError:
                pass
            fail(f"Could not update {CSV_FILE.name}: {exc}")

    booked_txt = "booked" if row["booked"] == "yes" else "not booked"
    print(f"Logged: {row['source']} — {booked_txt} ({row['date']})")


def read_rows(month=None):
    if month:
        validate_month(month)
    ensure_file()
    with CSVFileLock():
        try:
            with CSV_FILE.open(newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                if reader.fieldnames is None:
                    fail(f"{CSV_FILE.name} is missing a CSV header")
                missing_fields = [
                    field for field in FIELDS if field not in reader.fieldnames
                ]
                if missing_fields:
                    fail(
                        f"{CSV_FILE.name} is missing required column(s): "
                        + ", ".join(missing_fields)
                    )
                duplicate_fields = [
                    field for field in set(reader.fieldnames)
                    if reader.fieldnames.count(field) > 1
                ]
                if duplicate_fields:
                    fail(
                        f"{CSV_FILE.name} has duplicate column(s): "
                        + ", ".join(sorted(
                            field for field in duplicate_fields
                            if field is not None
                        ))
                    )
                rows = list(reader)
        except (OSError, csv.Error, UnicodeDecodeError) as exc:
            fail(f"Could not read {CSV_FILE.name}: {exc}")

    if month:
        filtered_rows = []
        for line_number, row in enumerate(rows, start=2):
            raw_date = (row.get("date") or "").strip()
            try:
                row_date = date.fromisoformat(raw_date)
            except (TypeError, ValueError):
                fail(
                    f"Invalid date in {CSV_FILE.name} on line "
                    f"{line_number}: {raw_date!r}"
                )
            if row_date.isoformat() != raw_date:
                fail(
                    f"Invalid date in {CSV_FILE.name} on line "
                    f"{line_number}: {raw_date!r}"
                )
            if row_date.strftime("%Y-%m") == month:
                filtered_rows.append(row)
        rows = filtered_rows
    return rows


def validate_month(month):
    try:
        year_text, month_text = month.split("-")
        year = int(year_text)
        month_number = int(month_text)
        if len(year_text) != 4 or len(month_text) != 2:
            raise ValueError
        date(year, month_number, 1)
    except (ValueError, AttributeError):
        fail("--month must be a valid YYYY-MM value")
    return month


def cmd_report(args):
    month = validate_month(args.month or date.today().strftime("%Y-%m"))
    rows = read_rows(month)

    if not rows:
        print(f"No leads logged for {month} yet.")
        return

    by_source = defaultdict(
        lambda: {"leads": 0, "booked": 0, "value": Decimal("0.00")}
    )

    for line_number, row in enumerate(rows, start=2):
        source = (row.get("source") or "").strip()
        if not source:
            fail(f"Missing source in {CSV_FILE.name} on line {line_number}")

        booked = (row.get("booked") or "").strip().lower()
        if booked not in ("yes", "no"):
            fail(
                f"Invalid booked value in {CSV_FILE.name} on line "
                f"{line_number}: {booked!r}"
            )

        s = by_source[source]
        s["leads"] += 1
        if booked == "yes":
            s["booked"] += 1

        value = parse_value(row.get("value"))
        if booked == "yes" and value is not None:
            s["value"] += value

    total_leads = sum(s["leads"] for s in by_source.values())
    total_booked = sum(s["booked"] for s in by_source.values())
    total_value = sum(
        (s["value"] for s in by_source.values()),
        start=Decimal("0.00"),
    )

    print(f"\nLead report — {month}")
    print(f"{'Source':<24}{'Leads':>6}{'Booked':>7}{'Booked $':>10}")
    print("-" * 50)

    for source, s in sorted(
        by_source.items(),
        key=lambda kv: -kv[1]["booked"],
    ):
        print(
            f"{source:<24}{s['leads']:>6} "
            f"{s['booked']:>7}{s['value']:>10.2f}"
        )

    print("-" * 50)
    print(
        f"{'TOTAL':<24}{total_leads:>6} "
        f"{total_booked:>7} {total_value:>10.2f}"
    )

    if total_leads:
        rate = 100.0 * total_booked / total_leads
        print(
            f"Booking rate: {rate:.0f}%  "
            f"({total_booked} of {total_leads} leads)"
        )

    print("\nCompare this with what your ad dashboard claims. The phone log wins.")


def main():
    p = argparse.ArgumentParser(description="Tiny lead-source tracker.")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add", help="Log one lead (one call/text).")
    a.add_argument(
        "--source",
        required=True,
        help='Where they found you, e.g. "Facebook ad", "Google", "Referral"',
    )
    a.add_argument(
        "--booked",
        choices=["yes", "no"],
        default="no",
        help="Did it turn into a booked job? (default: no)",
    )
    a.add_argument(
        "--value",
        help="Job value in dollars, if booked (optional)",
    )
    a.add_argument(
        "--note",
        help="Any note — name, job type, neighborhood (optional)",
    )
    a.set_defaults(func=cmd_add)

    r = sub.add_parser("report", help="Monthly report by source.")
    r.add_argument("--month", help="YYYY-MM (default: current month)")
    r.set_defaults(func=cmd_report)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
