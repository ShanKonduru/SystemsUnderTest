from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from billing.config import Settings
from billing.errors import BillingError, Conflict
from billing.installments import PLANS
from billing.plan_changes import change_plan, plan_options


def test_plan_options_cost_a_year_of_fees(client: TestClient) -> None:
    body = client.get("/policies/P-5002/plan-options").json()
    assert (body["policy_id"], body["plan"]) == ("P-5002", "quarterly")
    plans = [o["plan"] for o in body["options"]]
    assert plans == [p for p in PLANS if p in plans]          # in the order of PLANS
    premium = Decimal(body["annual_premium"])
    for o in body["options"]:
        assert o["installments"] == PLANS[o["plan"]]
        assert Decimal(o["yearly_cost"]) == premium + o["installments"] * Decimal(o["installment_fee"])


def test_plan_options_skip_plans_without_a_fee() -> None:
    options = plan_options(Decimal("100.00"), {"annual": Decimal("0.00"), "monthly": Decimal("3.00")})
    assert [(o.plan, o.yearly_cost) for o in options] == [("annual", Decimal("100.00")), ("monthly", Decimal("136.00"))]


def test_a_plan_change_replaces_the_unpaid_installments(client: TestClient) -> None:
    fee = next(o["installment_fee"] for o in client.get("/policies/P-5002/plan-options").json()["options"]
               if o["plan"] == "monthly")
    body = client.post("/policies/P-5002/plan", json={"plan": "monthly"}).json()
    assert (body["policy_id"], body["on"], body["plan_from"], body["plan_to"]) == (
        "P-5002", "2026-11-03", "quarterly", "monthly")
    assert body["installments"]
    assert sum(Decimal(i["amount"]) for i in body["installments"]) == Decimal(body["unpaid_premium"])
    assert {i["fee"] for i in body["installments"]} == {fee}
    assert all(date.fromisoformat(i["due_date"]) > date(2026, 11, 3) for i in body["installments"])
    assert client.get("/policies/P-5002").json()["plan"] == "monthly"
    assert client.get("/policies/P-5002/plan-options").json()["plan"] == "monthly"


def test_a_cancelled_policy_cannot_change_plan(client: TestClient) -> None:
    assert client.post("/policies/P-5002/cancel", json={"cancel_date": "2026-11-03"}).status_code == 200
    r = client.post("/policies/P-5002/plan", json={"plan": "monthly"})
    assert r.status_code == 409 and "only an active policy can change plan" in r.json()["detail"]


POLICY = {"id": "P-1", "plan": "quarterly", "effective_date": "2026-04-01", "annual_premium": "400.00"}
FEES = {"annual": Decimal("0.00"), "quarterly": Decimal("2.00"), "monthly": Decimal("3.00")}


@pytest.mark.parametrize(("plan", "on", "rows", "error", "message"), [
    ("weekly", date(2026, 11, 3), [], BillingError, "unknown plan 'weekly'"),
    ("quarterly", date(2026, 11, 3), [], BillingError, "already on the quarterly plan"),
    ("monthly", date(2026, 3, 1), [], BillingError, "the change date must be within the term"),
    ("monthly", date(2027, 4, 1), [], BillingError, "the change date must be within the term"),
    ("monthly", date(2027, 3, 31), [], Conflict, "no monthly installment falls due before"),
    ("monthly", date(2026, 11, 3),
     [{"number": 1, "amount": "400.00", "fee": "0.00", "paid_on": "2026-04-01", "paid_amount": "400.00"}],
     Conflict, "nothing left to pay"),
])
def test_refused_plan_changes(plan: str, on: date, rows: list[dict[str, str]], error: type[Exception],
                              message: str) -> None:
    with pytest.raises(error, match=message):
        change_plan(POLICY, rows, plan, on, FEES)


def test_settings_have_fees_for_the_plans_offered(settings: Settings) -> None:
    assert set(settings.installment_fees) <= set(PLANS)
