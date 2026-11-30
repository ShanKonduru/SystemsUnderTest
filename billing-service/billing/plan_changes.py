"""Changing a policy's payment plan during the term (BR-24): the premium not paid yet is spread over the new plan's
installments that are still to come."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from .dates import add_months
from .errors import BillingError, Conflict
from .installments import PLANS, Installment
from .money import from_cents, to_cents
from .refunds import premium_paid
from .renewals import renewal_date


@dataclass(frozen=True)
class PlanChange:
    plan_from: str
    plan_to: str
    unpaid_premium: Decimal
    installments: list[Installment]


@dataclass(frozen=True)
class PlanOption:
    plan: str
    installments: int
    installment_fee: Decimal
    yearly_cost: Decimal  # the premium plus a year of installment fees


def change_plan(
    policy: Mapping[str, Any], rows: Sequence[Mapping[str, Any]], plan: str, on: date, fees: Mapping[str, Decimal]
) -> PlanChange:
    """The installments that replace the unpaid ones when `policy` moves to `plan` on `on`. `rows` are the policy's
    installments as the store keeps them."""
    if plan not in PLANS:
        raise BillingError(f"unknown plan {plan!r}")
    if plan == policy["plan"]:
        raise BillingError(f"policy {policy['id']} is already on the {plan} plan")
    effective = date.fromisoformat(policy["effective_date"])
    end = renewal_date(effective)
    if not effective <= on < end:
        raise BillingError(f"the change date must be within the term {effective} to {end}")
    unpaid = Decimal(policy["annual_premium"]) - premium_paid(rows)
    if unpaid <= 0:
        raise Conflict(f"policy {policy['id']} has nothing left to pay")
    step = 12 // PLANS[plan]
    dues: list[date] = []
    while (due := add_months(on, (len(dues) + 1) * step)) < end:
        dues.append(due)
    if not dues:
        raise Conflict(f"no {plan} installment falls due before policy {policy['id']} renews on {end}")
    paid = sum(1 for row in rows if row["paid_on"] is not None)
    base, leftover = divmod(to_cents(unpaid), len(dues))
    return PlanChange(policy["plan"], plan, unpaid, [
        Installment(paid + k + 1, due, from_cents(base + (leftover if k == 0 else 0)), fees[plan])
        for k, due in enumerate(dues)
    ])


def plan_options(premium: Decimal, fees: Mapping[str, Decimal]) -> list[PlanOption]:
    """What a year of each plan the service has fees for would cost, in the order of PLANS."""
    return [PlanOption(plan, count, fees[plan], premium + count * fees[plan])
            for plan, count in PLANS.items() if plan in fees]
