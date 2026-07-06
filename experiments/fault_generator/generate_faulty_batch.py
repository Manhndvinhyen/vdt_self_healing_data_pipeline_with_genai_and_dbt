"""Generate deterministic faulty incoming batches for dbt self-healing tests.

The generated fault manifest is benchmark ground truth. It must not be added to
LLM repair context.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from datetime import date, timedelta
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PROFILES = {
    "clean": [],
    "basic_data_quality": ["null_customer_id", "duplicate_order_id", "invalid_order_status", "broken_order_customer_relationship"],
    "relationships_only": ["broken_order_customer_relationship"],
    "accepted_values_only": ["invalid_order_status", "invalid_payment_method"],
    "uniqueness_only": ["duplicate_customer_id", "duplicate_order_id", "duplicate_payment_id"],
    "mixed_data_quality": [
        "null_customer_id",
        "duplicate_customer_id",
        "duplicate_order_id",
        "invalid_order_status",
        "broken_order_customer_relationship",
        "invalid_payment_method",
    ],
}
ORDER_STATUSES = ["placed", "shipped", "completed", "return_pending", "returned"]
PAYMENT_METHODS = ["credit_card", "coupon", "bank_transfer", "gift_card"]
FIRST_NAMES = ["Michael", "Shawn", "Kathleen", "Jimmy", "Katherine", "Sarah", "Martin", "Ana", "Linh", "Minh"]
LAST_NAMES = ["P.", "M.", "R.", "Nguyen", "Tran", "Pham", "Le", "Hoang"]


def write_csv(path: Path, header: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=header)
        writer.writeheader()
        writer.writerows(rows)


def save_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def choose_row(rng: random.Random, rows: list[dict[str, Any]]) -> tuple[int, dict[str, Any]]:
    index = rng.randrange(len(rows))
    return index, rows[index]


def make_base_data(rng: random.Random, customer_count: int, order_count: int, payment_count: int) -> dict[str, list[dict[str, Any]]]:
    customers = [
        {
            "id": str(customer_id),
            "first_name": rng.choice(FIRST_NAMES),
            "last_name": rng.choice(LAST_NAMES),
        }
        for customer_id in range(1, customer_count + 1)
    ]
    start = date(2018, 1, 1)
    orders = [
        {
            "id": str(order_id),
            "user_id": str(rng.randint(1, customer_count)),
            "order_date": str(start + timedelta(days=rng.randint(0, 90))),
            "status": rng.choice(ORDER_STATUSES),
        }
        for order_id in range(1, order_count + 1)
    ]
    payments = [
        {
            "id": str(payment_id),
            "order_id": str(rng.randint(1, order_count)),
            "payment_method": rng.choice(PAYMENT_METHODS),
            "amount": str(rng.randint(100, 25000)),
        }
        for payment_id in range(1, payment_count + 1)
    ]
    return {"raw_customers.csv": customers, "raw_orders.csv": orders, "raw_payments.csv": payments}


def inject_faults(data: dict[str, list[dict[str, Any]]], fault_types: list[str], rng: random.Random) -> list[dict[str, Any]]:
    injected: list[dict[str, Any]] = []
    customers = data["raw_customers.csv"]
    orders = data["raw_orders.csv"]
    payments = data["raw_payments.csv"]

    for fault_type in fault_types:
        if fault_type == "null_customer_id":
            index, row = choose_row(rng, customers)
            original = row["id"]
            row["id"] = ""
            injected.append(
                {
                    "fault_type": fault_type,
                    "file": "raw_customers.csv",
                    "column": "id",
                    "rows": [index + 2],
                    "original_value": original,
                    "injected_value": "",
                    "expected_failure": "not_null test on stg_customers.customer_id",
                }
            )
        elif fault_type == "duplicate_customer_id":
            source_index, source = choose_row(rng, customers)
            target_index, target = choose_row(rng, customers)
            if source_index == target_index:
                target_index = (target_index + 1) % len(customers)
                target = customers[target_index]
            original = target["id"]
            target["id"] = source["id"]
            injected.append(
                {
                    "fault_type": fault_type,
                    "file": "raw_customers.csv",
                    "column": "id",
                    "rows": [source_index + 2, target_index + 2],
                    "original_value": original,
                    "injected_value": source["id"],
                    "expected_failure": "unique test on stg_customers.customer_id",
                }
            )
        elif fault_type == "duplicate_order_id":
            source_index, source = choose_row(rng, orders)
            target_index, target = choose_row(rng, orders)
            if source_index == target_index:
                target_index = (target_index + 1) % len(orders)
                target = orders[target_index]
            original = target["id"]
            target["id"] = source["id"]
            injected.append(
                {
                    "fault_type": fault_type,
                    "file": "raw_orders.csv",
                    "column": "id",
                    "rows": [source_index + 2, target_index + 2],
                    "original_value": original,
                    "injected_value": source["id"],
                    "expected_failure": "unique test on stg_orders.order_id",
                }
            )
        elif fault_type == "invalid_order_status":
            index, row = choose_row(rng, orders)
            original = row["status"]
            row["status"] = rng.choice(["unknown", "cancelled_bad", "bad_status"])
            injected.append(
                {
                    "fault_type": fault_type,
                    "file": "raw_orders.csv",
                    "column": "status",
                    "rows": [index + 2],
                    "original_value": original,
                    "injected_value": row["status"],
                    "expected_failure": "accepted_values test on stg_orders.status",
                }
            )
        elif fault_type == "broken_order_customer_relationship":
            index, row = choose_row(rng, orders)
            original = row["user_id"]
            row["user_id"] = str(900000 + rng.randint(1, 999))
            injected.append(
                {
                    "fault_type": fault_type,
                    "file": "raw_orders.csv",
                    "column": "user_id",
                    "rows": [index + 2],
                    "original_value": original,
                    "injected_value": row["user_id"],
                    "expected_failure": "relationships test from stg_orders.customer_id to stg_customers.customer_id",
                }
            )
        elif fault_type == "duplicate_payment_id":
            source_index, source = choose_row(rng, payments)
            target_index, target = choose_row(rng, payments)
            if source_index == target_index:
                target_index = (target_index + 1) % len(payments)
                target = payments[target_index]
            original = target["id"]
            target["id"] = source["id"]
            injected.append(
                {
                    "fault_type": fault_type,
                    "file": "raw_payments.csv",
                    "column": "id",
                    "rows": [source_index + 2, target_index + 2],
                    "original_value": original,
                    "injected_value": source["id"],
                    "expected_failure": "unique test on stg_payments.payment_id",
                }
            )
        elif fault_type == "invalid_payment_method":
            index, row = choose_row(rng, payments)
            original = row["payment_method"]
            row["payment_method"] = rng.choice(["crypto_bad", "wire_unknown", "bad_method"])
            injected.append(
                {
                    "fault_type": fault_type,
                    "file": "raw_payments.csv",
                    "column": "payment_method",
                    "rows": [index + 2],
                    "original_value": original,
                    "injected_value": row["payment_method"],
                    "expected_failure": "accepted_values test on stg_payments.payment_method",
                }
            )
        else:
            raise ValueError(f"Unsupported fault_type: {fault_type}")

    return injected


def parse_fault_types(profile: str, fault_types: str) -> list[str]:
    if fault_types.strip():
        return [item.strip() for item in fault_types.split(",") if item.strip()]
    if profile not in DEFAULT_PROFILES:
        raise ValueError(f"Unknown fault profile: {profile}. Available profiles: {', '.join(sorted(DEFAULT_PROFILES))}")
    return list(DEFAULT_PROFILES[profile])


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate a deterministic incoming batch with known injected data faults.")
    parser.add_argument("--batch-id", required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--fault-profile", default="basic_data_quality", choices=sorted(DEFAULT_PROFILES))
    parser.add_argument("--fault-types", default="", help="Comma-separated explicit fault types. Overrides --fault-profile.")
    parser.add_argument("--customers", type=int, default=100)
    parser.add_argument("--orders", type=int, default=120)
    parser.add_argument("--payments", type=int, default=140)
    parser.add_argument("--output-root", default=str(PROJECT_ROOT / "data" / "incoming_batches"))
    parser.add_argument("--manifest-root", default=str(PROJECT_ROOT / "experiments" / "generated_faults"))
    args = parser.parse_args()

    rng = random.Random(args.seed)
    fault_types = parse_fault_types(args.fault_profile, args.fault_types)
    data = make_base_data(rng, args.customers, args.orders, args.payments)
    injected = inject_faults(data, fault_types, rng)

    output_dir = Path(args.output_root) / args.batch_id
    write_csv(output_dir / "raw_customers.csv", ["id", "first_name", "last_name"], data["raw_customers.csv"])
    write_csv(output_dir / "raw_orders.csv", ["id", "user_id", "order_date", "status"], data["raw_orders.csv"])
    write_csv(output_dir / "raw_payments.csv", ["id", "order_id", "payment_method", "amount"], data["raw_payments.csv"])

    manifest_dir = Path(args.manifest_root) / args.batch_id
    fault_spec = {
        "batch_id": args.batch_id,
        "seed": args.seed,
        "fault_profile": args.fault_profile,
        "fault_types": fault_types,
        "row_counts": {
            "raw_customers.csv": args.customers,
            "raw_orders.csv": args.orders,
            "raw_payments.csv": args.payments,
        },
        "database": "duckdb",
    }
    fault_manifest = {
        **fault_spec,
        "incoming_batch_path": str(output_dir),
        "injected_faults": injected,
        "llm_visibility": "Do not include this manifest or fault_spec in failure_context.json or LLM prompts.",
    }
    save_json(manifest_dir / "fault_spec.json", fault_spec)
    save_json(manifest_dir / "fault_manifest.json", fault_manifest)
    print(json.dumps({"batch_id": args.batch_id, "batch_dir": str(output_dir), "fault_manifest": str(manifest_dir / "fault_manifest.json"), "fault_count": len(injected)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
