"""Generate a realistic, fully synthetic 6-month AED bank statement with planted anomalies.

Outputs (in data/demo/):
  * demo_bank_statement.csv   - bank-style export (Debit/Credit columns) used by the demo
  * labeled_transactions.csv  - same rows with ground-truth category + planted-anomaly labels (eval)
  * demo_setup.yaml           - demo profile and monthly budgets

Planted anomalies (December 2026):
  1. amount_outlier            - unusually large Carrefour basket
  2. duplicate_charge          - same Amazon order charged twice, one day apart
  3. new_merchant_high_amount  - first-ever luxury watch purchase
  4. subscription_price_change - Netflix price increase
  5. category_spike            - festive-season dining surge

No real person or account data is used. Merchant names are illustrative only.
"""

from __future__ import annotations

import argparse
import csv
import random
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import yaml

START = date(2026, 7, 1)
END = date(2026, 12, 27)
OPENING_BALANCE = 42_000.00


@dataclass
class Row:
    day: date
    description: str
    amount: float  # negative = debit
    category: str
    anomaly: str = ""


def ref(rng: random.Random, digits: int = 6) -> str:
    return "".join(rng.choice("0123456789") for _ in range(digits))


def month_starts() -> list[date]:
    months, d = [], START
    while d <= END:
        months.append(d)
        d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return months


def on_day(month: date, day: int) -> date:
    return month.replace(day=min(day, 28 if month.month == 2 else 30 if month.month in (4, 6, 9, 11) else 31))


def generate(seed: int) -> list[Row]:
    rng = random.Random(seed)
    rows: list[Row] = []

    def add(day: date, desc: str, amount: float, category: str, anomaly: str = "") -> None:
        if START <= day <= END:
            rows.append(Row(day, desc, round(amount, 2), category, anomaly))

    def days(month: date) -> list[date]:
        nxt = date(month.year + (month.month == 12), month.month % 12 + 1, 1)
        return [month + timedelta(days=i) for i in range((nxt - month).days)]

    for month in month_starts():
        is_dec = month.month == 12
        summer = month.month in (7, 8, 9)
        # ---------------- fixed & recurring ----------------
        add(on_day(month, 25), f"SALARY TRANSFER ACME TECH SOLUTIONS FZ LLC REF {ref(rng)}", 28_000, "income")
        add(on_day(month, 1), f"RENT PAYMENT BLUE HORIZON PROPERTIES CHQ {ref(rng, 4)}", -8_500, "housing")
        add(
            on_day(month, 3),
            f"EMPOWER DISTRICT COOLING {ref(rng, 8)}",
            -(rng.uniform(420, 520) if summer else rng.uniform(260, 330)),
            "housing",
        )
        add(
            on_day(month, 6),
            f"DEWA BILL PAYMENT {ref(rng, 10)}",
            -(rng.uniform(640, 780) if summer else rng.uniform(380, 470)),
            "utilities",
        )
        add(on_day(month, 9), f"ETISALAT POSTPAID {ref(rng, 9)}", -349.00, "utilities")
        add(on_day(month, 11), f"DU HOME INTERNET {ref(rng, 8)}", -389.00, "utilities")
        add(
            on_day(month, 5),
            "NETFLIX.COM",
            -(63.00 if is_dec else 49.00),
            "subscriptions",
            "subscription_price_change" if is_dec else "",
        )
        add(on_day(month, 14), f"SPOTIFY P{ref(rng, 8)}", -21.99, "subscriptions")
        add(on_day(month, 18), "ICLOUD STORAGE APPLE.COM/BILL", -11.99, "subscriptions")
        add(on_day(month, 2), "FITNESS FIRST MEMBERSHIP DUBAI", -299.00, "health")
        add(on_day(month, 26), "STANDING ORDER TO SAVINGS A/C 0042", -4_000, "savings")
        add(on_day(month, rng.randint(8, 20)), "GENTS SALON BARBER JLT", -rng.uniform(70, 120), "personal_care")

        for d in days(month):
            wd = d.weekday()
            # ---------------- groceries ----------------
            if wd == 5:
                add(d, f"POS {ref(rng, 4)} CARREFOUR MOE DUBAI AE", -rng.uniform(220, 420), "groceries")
            if wd == 2 and rng.random() < 0.6:
                add(d, "LULU HYPERMARKET AL BARSHA DUBAI", -rng.uniform(90, 230), "groceries")
            if rng.random() < 0.05:
                add(d, "KIBSONS ONLINE GROCERY", -rng.uniform(80, 160), "groceries")
            # ---------------- dining (December surge) ----------------
            talabat_p = 0.55 if is_dec else 0.28
            if rng.random() < talabat_p:
                add(d, f"TALABAT DUBAI {ref(rng, 5)}", -rng.uniform(45, 120), "dining")
            if rng.random() < (0.25 if is_dec else 0.12):
                add(d, "DELIVEROO DUBAI", -rng.uniform(55, 130), "dining")
            if wd < 5 and rng.random() < 0.35:
                add(d, "STARBUCKS DUBAI MALL", -rng.uniform(18, 35), "dining")
            if wd in (3, 4) and rng.random() < (0.5 if is_dec else 0.2):
                add(d, "THE COFFEE CLUB JBR", -rng.uniform(90, 210), "dining")
            # ---------------- transport ----------------
            if rng.random() < 0.25:
                add(d, f"CAREEM RIDE {ref(rng, 6)}", -rng.uniform(22, 60), "transport")
            if rng.random() < 0.08:
                add(d, "UBER *TRIP HELP.UBER.COM", -rng.uniform(30, 75), "transport")
            if wd == 0:
                add(d, f"ENOC FUEL STATION {ref(rng, 4)} DUBAI", -rng.uniform(120, 175), "transport")
            if d.day in (4, 19):
                add(d, "SALIK TOPUP RTA", -100.00, "transport")
            # ---------------- shopping & leisure ----------------
            if rng.random() < 0.07:
                add(d, f"AMAZON.AE ORDER {ref(rng, 7)}", -rng.uniform(40, 330), "shopping")
            if rng.random() < 0.04:
                add(d, "NOON.COM DUBAI", -rng.uniform(50, 280), "shopping")
            if wd == 4 and rng.random() < 0.3:
                add(d, "VOX CINEMAS MOE", -rng.uniform(90, 170), "entertainment")
            if rng.random() < 0.03:
                add(d, "ASTER PHARMACY DUBAI", -rng.uniform(35, 140), "health")

    # ---------------- one-offs (realistic, not anomalies) ----------------
    add(date(2026, 7, 2), "ANNUAL CARD FEE", -300.00, "fees")
    add(date(2026, 8, 7), f"EMIRATES AIRLINE TICKET {ref(rng, 8)}", -3_240.00, "travel")
    add(date(2026, 8, 9), "BOOKING.COM HOTEL AMSTERDAM", -1_410.00, "travel")
    add(date(2026, 8, 21), "INTL TRANSACTION FEE", -38.40, "fees")
    add(date(2026, 9, 3), "INWARD REMITTANCE FREELANCE CONSULTING", 3_500.00, "income")
    add(date(2026, 9, 15), "IKEA FESTIVAL CITY DUBAI", -612.00, "shopping")
    add(date(2026, 9, 20), "UDEMY ONLINE COURSE", -59.00, "education")
    add(date(2026, 10, 4), "MEDCARE CLINIC JUMEIRAH", -350.00, "health")
    add(date(2026, 10, 12), "KINOKUNIYA BOOKS DUBAI MALL", -146.00, "education")
    add(date(2026, 10, 17), "TRANSFER MOBILE BANKING TO A. HASSAN", -600.00, "other")
    add(date(2026, 11, 8), "ATM CASH WITHDRAWAL DIFC", -500.00, "other")
    add(date(2026, 11, 22), "CENTREPOINT DUBAI MALL", -268.00, "shopping")
    add(date(2026, 12, 6), "TRANSFER MOBILE BANKING TO A. HASSAN", -600.00, "other")

    # ---------------- planted anomalies (December) ----------------
    add(date(2026, 12, 13), "POS 7781 CARREFOUR MOE DUBAI AE", -1_486.50, "groceries", "amount_outlier")
    add(date(2026, 12, 19), "AMAZON.AE ORDER 4417201", -289.00, "shopping", "duplicate_charge")
    add(date(2026, 12, 20), "AMAZON.AE ORDER 4417202", -289.00, "shopping", "duplicate_charge")
    add(date(2026, 12, 21), "LUXE TIMEPIECES DUBAI MALL", -4_850.00, "shopping", "new_merchant_high_amount")
    add(date(2026, 12, 12), "FESTIVE BRUNCH PALM HOTEL", -780.00, "dining", "category_spike")
    add(date(2026, 12, 24), "CHRISTMAS EVE DINNER MARINA", -640.00, "dining", "category_spike")

    rows.sort(key=lambda r: (r.day, r.amount))
    return rows


def write_outputs(rows: list[Row], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    balance = OPENING_BALANCE
    with (out_dir / "demo_bank_statement.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["Transaction Date", "Description", "Debit", "Credit", "Balance"])
        for r in rows:
            balance += r.amount
            writer.writerow(
                [
                    r.day.strftime("%d/%m/%Y"),
                    r.description,
                    f"{-r.amount:,.2f}" if r.amount < 0 else "",
                    f"{r.amount:,.2f}" if r.amount > 0 else "",
                    f"{balance:,.2f}",
                ]
            )
    with (out_dir / "labeled_transactions.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["date", "description", "amount", "true_category", "planted_anomaly"])
        for r in rows:
            writer.writerow([r.day.isoformat(), r.description, f"{r.amount:.2f}", r.category, r.anomaly])

    setup = {
        "profile": {
            "display_name": "Demo User",
            "monthly_income": 28000,
            "savings_goal_pct": 20,
            "goals": "Build a 6-month emergency fund and save for a family trip in summer 2027.",
        },
        "budgets": {
            "housing": 9000,
            "utilities": 1400,
            "groceries": 2200,
            "dining": 1800,
            "transport": 1300,
            "shopping": 1000,
            "entertainment": 300,
            "subscriptions": 100,
            "health": 600,
            "education": 200,
            "travel": 800,
            "personal_care": 150,
            "fees": 50,
            "other": 400,
        },
    }
    (out_dir / "demo_setup.yaml").write_text(yaml.safe_dump(setup, sort_keys=False), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path, default=Path("data/demo"))
    args = parser.parse_args()
    rows = generate(args.seed)
    write_outputs(rows, args.out)
    planted = sum(1 for r in rows if r.anomaly)
    print(f"Wrote {len(rows)} transactions ({START} to {END}), {planted} planted anomaly rows -> {args.out}")


if __name__ == "__main__":
    main()
