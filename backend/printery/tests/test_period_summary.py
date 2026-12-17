"""Everyone can see what moved in a period; extra orders of the same class are added together."""
import pytest

from printery.tests.test_flow import api, post, team  # noqa: F401
from printery.tests.test_bulk_moves import make_exam

pytestmark = pytest.mark.django_db


def test_each_person_sees_their_part_and_extra_orders_add_up(api, team):
    a = make_exam(api, team, "EOT · P.7")
    extra = make_exam(api, team, "EOT · P.7 (order 2)")
    for e, q in ((a, 20), (extra, 10)):
        x = post(api["store"], "/api/issues/", {"exam": e["id"], "sales": team["sales"].id, "qty": q})
        post(api["sales"], f"/api/issues/{x['id']}/accept/", {"counted": q})
    owner = api["owner"].get("/api/period-summary/?period=all").data
    p7 = next(r for r in owner["rows"] if r["name"] == "EOT · P.7")
    assert p7["issued"] == 30 and p7["printed"] == 100 and len([r for r in owner["rows"] if "P.7" in r["name"]]) == 1
    assert owner["people"][0]["issued"] == 30
    sales = api["sales"].get("/api/period-summary/?period=all").data
    assert sales["role"] == "sales" and sales["totals"]["received"] == 30 and "printed" not in sales["totals"]
    store = api["store"].get("/api/period-summary/?period=all").data
    assert store["totals"]["issued"] == 30 and store["people"] == []
    printer = api["printer"].get("/api/period-summary/?period=all").data
    assert printer["totals"]["printed"] == 100
    assert api["owner"].get("/api/period-summary/?period=all&file=xlsx").status_code == 200
    assert api["sales"].get("/api/period-summary/?period=all&file=pdf").status_code == 200
    none = api["owner"].get("/api/period-summary/?from=2001-01-01&to=2001-01-31").data
    assert none["rows"] == []
