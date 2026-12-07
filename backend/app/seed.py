"""Demo data: a clothing shop (default 500 products / ~3,000 variants / 6 months of bills) or a grocery shop.

Run on an empty, migrated database:
    python -m app.seed --profile clothing
    python -m app.seed --profile grocery --products 60 --days 30
Logins created: admin / Admin1234 (PIN 1234) and asha / Asha12345 (PIN 5678).
"""

from __future__ import annotations

import argparse
import functools
import os
import random
import sys
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app import bootstrap
from app.modules.catalogue.application import services as catalogue
from app.modules.customers.application import services as customers
from app.modules.customers.infrastructure.models import Customer
from app.modules.inventory.application import services as inventory
from app.modules.pos.application import services as pos
from app.modules.pos.domain.billing import PaymentInput
from app.modules.users.application import services as users
from app.modules.users.infrastructure.models import User
from app.shared.db import models as _models  # noqa: F401
from app.shared.db.base import session_factory
from app.shared.kernel.errors import DomainError
from app.shared.kernel.ids import set_clock, utcnow

NAMES = {
    "clothing": ["Classic", "Urban", "Comfort", "Premium", "Everyday", "Festive", "Linen", "Denim", "Cotton", "Slim"],
    "grocery": ["Daily", "Fresh", "Organic", "Family", "Value", "Gold", "Pure", "Farm", "Select", "Home"],
}
FIRST = ["Priya", "Rahul", "Anita", "Vikram", "Sneha", "Arjun", "Kavya", "Rohan", "Meera", "Karan", "Divya", "Amit"]


def _fixed(moment: datetime) -> datetime:
    return moment


def leaf_categories(session: Session) -> list[Any]:
    cats = catalogue.list_categories(session)
    parents = {c.parent_id for c in cats if c.parent_id}
    return [c for c in cats if c.id not in parents and c.parent_id is not None]


def seed(profile: str, products: int, days: int, bills_per_day: int, rng: random.Random) -> None:
    s = session_factory()()
    if bootstrap.is_set_up(s):
        sys.exit("Database already has data; seed only an empty database.")
    bootstrap.setup(
        s,
        {
            "store": {
                "name": "Demo Fashion" if profile == "clothing" else "Demo Mart",
                "address": "CG Road, Ahmedabad",
                "gstin": "24ABCDE1234F1Z5",
                "state_code": "24",
                "phone": "9876543210",
            },
            "admin_username": "admin",
            "admin_full_name": "Shop Owner",
            "admin_email": os.environ.get("RETAILOS_DEMO_ADMIN_EMAIL", "admin@retailos-demo.example"),
            "admin_password": "Admin1234",
            "admin_pin": "1234",
            "template": profile,
        },
    )
    admin = users.actor_for(s.query(User).filter_by(username="admin").one())
    _, emp_role = users.ensure_builtin_roles(s)
    users.create_user(
        s,
        admin,
        {
            "username": "asha",
            "full_name": "Asha (cashier)",
            "email": os.environ.get("RETAILOS_DEMO_CASHIER_EMAIL", "asha@retailos-demo.example"),
            "password": "Asha12345",
            "pin": "5678",
            "role_id": emp_role.id,
        },
    )
    s.commit()

    start = utcnow() - timedelta(days=days)
    set_clock(lambda: start)
    leaves = leaf_categories(s)
    variant_ids = []
    for i in range(products):
        cat = leaves[i % len(leaves)]
        specs = [a for a in catalogue.effective_attributes(s, cat.id) if a.is_variant and a.options]
        values = {
            a.name: [o.label for o in rng.sample(list(a.options), min(len(a.options), 3 if n == 0 else 2))]
            for n, a in enumerate(specs[:2])
        }
        price = Decimal(rng.choice([199, 299, 499, 799, 999, 1299, 1499, 1999, 2499, 2999, 3499]))
        if profile == "grocery":
            price = Decimal(rng.choice([20, 35, 45, 60, 85, 120, 240, 399]))
        try:
            p = catalogue.create_product(
                s,
                admin,
                {
                    "category_id": cat.id,
                    "name": f"{rng.choice(NAMES[profile])} {cat.name} {i + 1}",
                    "brand": rng.choice(["Acme", "Zed", "Nova", "Basic"]),
                    "variants": {
                        "values": values,
                        "cost_price": str((price * Decimal("0.55")).quantize(Decimal("1"))),
                        "selling_price": str(price),
                        "mrp": str(price),
                    },
                },
            )
        except DomainError as exc:
            print(f"skipped product in {cat.name}: {exc.message}")
            continue
        vs = list(catalogue.get_product(s, p.id).variants)
        for v in vs:
            v.reorder_level = Decimal("3")
        inventory.create_goods_receipt(
            s,
            admin,
            {
                "lines": [
                    {"variant_id": v.id, "qty": Decimal(rng.randint(8, 30)), "unit_cost": Decimal(v.cost_price)}
                    for v in vs
                ]
            },
        )
        variant_ids += [v.id for v in vs]
        if i % 50 == 49:
            s.commit()
            print(f"{i + 1} products")
    s.commit()

    for n in range(80):
        try:
            c = customers.quick_add(
                s,
                admin,
                f"{rng.choice(FIRST)} {n}",
                f"98{rng.randint(10_000_000, 99_999_999)}",
                consent_invoice=rng.random() < 0.7,
            )
            if rng.random() < 0.3:
                c.birthday = (start - timedelta(days=rng.randint(7000, 15000))).date()
        except DomainError:
            continue
    s.commit()
    cust_ids = [c.id for c in s.query(Customer)]
    cashier = users.actor_for(s.query(User).filter_by(username="asha").one())

    bills = 0
    for day in range(days):
        for b in range(rng.randint(max(1, bills_per_day - 5), bills_per_day + 5)):
            moment = start + timedelta(days=day, hours=rng.randint(4, 13), minutes=b)
            set_clock(functools.partial(_fixed, moment))
            who = rng.choice([admin, cashier])
            try:
                inv = pos.create_draft(s, who, rng.choice(cust_ids) if rng.random() < 0.6 else None)
                for vid in rng.sample(variant_ids, rng.randint(1, 4)):
                    pos.add_line(s, who, inv.id, variant_id=vid, barcode=None, quantity=Decimal(1))
                pos.pay(
                    s,
                    who,
                    inv.id,
                    [PaymentInput(rng.choice(["CASH", "UPI", "CARD"]), Decimal(inv.grand_total), reference="DEMO")],
                )
                s.commit()
                bills += 1
            except DomainError:
                s.rollback()
        if day % 30 == 29:
            print(f"day {day + 1}: {bills} bills")
    set_clock(None)
    print(f"Done: {len(variant_ids)} variants, {len(cust_ids)} customers, {bills} bills.")
    s.close()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", choices=["clothing", "grocery"], default="clothing")
    ap.add_argument("--products", type=int, default=500)
    ap.add_argument("--days", type=int, default=180)
    ap.add_argument("--bills-per-day", type=int, default=15)
    ap.add_argument("--random-seed", type=int, default=42)
    args = ap.parse_args()
    seed(args.profile, args.products, args.days, args.bills_per_day, random.Random(args.random_seed))


if __name__ == "__main__":
    main()
