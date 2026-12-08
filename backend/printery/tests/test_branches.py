"""Branches and branch managers: each branch sees and manages only its own records."""
import pytest
from rest_framework.test import APIClient

from accounts.models import Branch, SignIn, User
from printery.models import Exam, Notification, School, Visit
from printery.tests.test_flow import client_for, full_flow, sell

pytestmark = pytest.mark.django_db
PW = "secret-pass-1"


@pytest.fixture
def admin():
    return User.objects.create_user("boss", password=PW, role="owner", first_name="Boss")


def branch_team(branch, prefix):
    mk = lambda u, r: User.objects.create_user(f"{prefix}{u}", password=PW, role=r, first_name=f"{prefix}{u}".title(), branch=branch)  # noqa: E731
    team = {"owner": mk("manager", "manager"), "printer": mk("printer", "printer"), "store": mk("store", "store"),
            "sales": mk("sales", "sales")}
    return team, {k: client_for(u) for k, u in team.items()}


@pytest.fixture
def two(admin):
    """Two branches, each with a manager, printer, store keeper and sales person, and a sale done in each."""
    a, b = Branch.objects.create(name="Kampala"), Branch.objects.create(name="Mbarara")
    ta, aa = branch_team(a, "a")
    tb, ab = branch_team(b, "b")
    exam_a = full_flow(aa, ta)
    assert sell(aa, exam_a).status_code == 201
    exam_b = full_flow(ab, tb)
    assert sell(ab, exam_b, **{"new_school.name": "Ntare School", "note_no": "B-1"}).status_code == 201
    return {"a": a, "b": b, "ta": ta, "tb": tb, "aa": aa, "ab": ab, "exam_a": exam_a, "exam_b": exam_b, "admin": client_for(admin)}


def test_records_land_in_the_branch_of_who_made_them(two):
    assert Exam.unscoped.get(pk=two["exam_a"]["id"]).branch == two["a"]
    assert Exam.unscoped.get(pk=two["exam_b"]["id"]).branch == two["b"]
    assert Visit.unscoped.get(exam_id=two["exam_b"]["id"]).branch == two["b"]
    assert School.unscoped.get(name="Ntare School").branch == two["b"]


def test_each_branch_sees_only_its_own(two):
    aa, ab = two["aa"]["owner"], two["ab"]["owner"]
    names = lambda c: [e["name"] for e in c.get("/api/summary/overview/").data["exams"]]  # noqa: E731
    assert len(names(aa)) == 1 and len(names(ab)) == 1
    assert [s["name"] for s in aa.get("/api/summary/overview/").data["sales"]] == ["Asales"]
    # Guessing another branch's id finds nothing.
    assert aa.get(f"/api/exams/{two['exam_b']['id']}/").status_code == 404
    assert ab.get("/api/visits/").data and all(v["school_name"] == "Ntare School" for v in ab.get("/api/visits/").data)
    assert [s["name"] for s in aa.get("/api/schools/").data] == ["St Mary's SS"]
    assert aa.post("/api/cancel/", {"type": "exam", "id": two["exam_b"]["id"], "reason": "x"}, format="json").status_code == 404
    # A store keeper can't issue copies to another branch's sales person.
    r = two["aa"]["store"].post("/api/issues/", {"exam": two["exam_a"]["id"], "sales": two["tb"]["sales"].id, "qty": 1, "serials": "41"}, format="json")
    assert r.status_code == 400 and "another branch" in str(r.data)
    # Nor use another branch's exam at all.
    r = two["aa"]["store"].post("/api/issues/", {"exam": two["exam_b"]["id"], "sales": two["ta"]["sales"].id, "qty": 1, "serials": "41"}, format="json")
    assert r.status_code == 400


def test_super_admin_sees_every_branch_and_picks_one_to_make_changes(two):
    c = two["admin"]
    assert len(c.get("/api/summary/overview/").data["exams"]) == 2
    findings = c.get("/api/summary/audit/").data["findings"]
    assert all(f["text"].startswith(("Kampala: ", "Mbarara: ")) for f in findings)
    exam = {"name": "P.7 SST", "ordered_qty": 10, "price": 1000, "pages": 2, "sides": 1, "numbered": False}
    r = c.post("/api/exams/", exam, format="json")
    assert r.status_code == 403 and "Choose a branch" in r.data["detail"]
    r = c.post("/api/exams/", exam, format="json", HTTP_X_BRANCH=str(two["b"].id))
    assert r.status_code == 201 and Exam.unscoped.get(pk=r.data["id"]).branch == two["b"]
    assert len(c.get("/api/summary/overview/", HTTP_X_BRANCH=str(two["a"].id)).data["exams"]) == 1
    rows = {b["name"]: b for b in c.get("/api/branches/").data}
    assert rows["Kampala"]["kpis"]["sold"] == 30 and rows["Kampala"]["managers"][0]["name"] == "Amanager"
    assert rows["Mbarara"]["staff"]["sales"] == 1 and rows["Mbarara"]["exams"] == 2


def test_only_the_super_admin_manages_branches(two):
    assert two["aa"]["owner"].get("/api/branches/").status_code == 403
    assert two["aa"]["owner"].post("/api/branches/", {"name": "Gulu"}, format="json").status_code == 403
    r = two["admin"].post("/api/branches/", {"name": "Gulu", "location": "Gulu town"}, format="json")
    assert r.status_code == 201
    assert two["admin"].post("/api/branches/", {"name": "gulu"}, format="json").status_code == 400


def test_managers_run_their_own_team(two):
    aa = two["aa"]["owner"]
    # A manager sees and adds workers of their own branch only.
    usernames = {u["username"] for u in aa.get("/api/users/").data}
    assert usernames == {"amanager", "aprinter", "astore", "asales"}
    r = aa.post("/api/users/", {"username": "anew", "first_name": "New", "role": "sales", "password": PW, "branch": two["b"].id}, format="json")
    assert r.status_code == 201 and User.objects.get(username="anew").branch == two["a"]
    # ...but can't make managers or super admins, or touch another branch.
    assert aa.post("/api/users/", {"username": "x1", "first_name": "X", "role": "manager", "password": PW}, format="json").status_code == 400
    assert aa.post("/api/users/", {"username": "x2", "first_name": "X", "role": "owner", "password": PW}, format="json").status_code == 400
    assert aa.patch(f"/api/users/{two['tb']['sales'].id}/", {"phone": "0700"}, format="json").status_code == 404
    assert aa.patch(f"/api/users/{two['ta']['owner'].id}/", {"role": "owner"}, format="json").status_code == 400


def test_super_admin_adds_managers_to_a_branch(two):
    c = two["admin"]
    r = c.post("/api/users/", {"username": "m2", "first_name": "Mary", "role": "manager", "password": PW}, format="json")
    assert r.status_code == 400 and "branch" in r.data
    r = c.post("/api/users/", {"username": "m2", "first_name": "Mary", "role": "manager", "password": PW, "branch": two["b"].id}, format="json")
    assert r.status_code == 201 and r.data["branch_name"] == "Mbarara"
    # Added while looking at one branch, a worker joins that branch.
    r = c.post("/api/users/", {"username": "p2", "first_name": "Pat", "role": "printer", "password": PW}, format="json", HTTP_X_BRANCH=str(two["a"].id))
    assert r.status_code == 201 and User.objects.get(username="p2").branch == two["a"]
    r = c.post("/api/users/", {"username": "o2", "first_name": "Olive", "role": "owner", "password": PW, "branch": two["a"].id}, format="json")
    assert r.status_code == 201 and User.objects.get(username="o2").branch is None


def test_notifications_go_to_the_branch_manager(two, django_capture_on_commit_callbacks):
    ta, tb, admin = two["ta"], two["tb"], User.objects.get(username="boss")
    with django_capture_on_commit_callbacks(execute=True):
        sell(two["aa"], two["exam_a"], **{"new_school.name": "Kololo SS", "note_no": "A-9", "serials": "31-35", "copies": 5, "paid": 10000})
    titles = lambda u: list(Notification.objects.filter(recipient=u).values_list("title", flat=True))  # noqa: E731
    assert any("sold 5 copies to Kololo SS" in t for t in titles(ta["owner"]))
    assert not any("Kololo" in t for t in titles(tb["owner"]))
    # The super admin gets a copy of every alert, saying which branch and who it went to.
    copy = Notification.objects.get(recipient=admin, title__contains="sold 5 copies to Kololo SS")
    assert copy.title.startswith(f"{two['a'].name} · ") and copy.body.startswith("Sent to ")
    # Even one meant only for a sales person, pointing to a screen the super admin can open.
    s = ta["sales"]
    Notification.objects.filter(recipient__in=[s, admin]).delete()
    with django_capture_on_commit_callbacks(execute=True):
        from printery.branching import use_branch
        from printery.notify import tell
        with use_branch(two["a"]):
            tell([s], "Your day close was confirmed", "", "/field")
    copy = Notification.objects.get(recipient=admin)
    assert s.display_name in copy.body and copy.link == "/owner"
    # Not about their own actions, and only once for a repeated warning.
    with django_capture_on_commit_callbacks(execute=True):
        with use_branch(two["a"]):
            tell([s], "Same warning", key="k1")
            tell([s], "Same warning", key="k1")
            tell([s], "Admin was told already", exclude=admin)
            tell([s, admin], "Admin is a recipient")
    assert Notification.objects.filter(recipient=admin, title__endswith="Same warning").count() == 1
    assert not Notification.objects.filter(recipient=admin, title__endswith="Admin was told already").exists()
    assert Notification.objects.filter(recipient=admin, title="Admin is a recipient").count() == 1
    # Urgent warnings reach the super admin too.
    with django_capture_on_commit_callbacks(execute=True):
        full_flow(two["ab"], tb, meter_after=1000 + 130 * 8 + 2)
    assert Notification.objects.filter(recipient=admin, title="Fraud warning").exists()
    assert not Notification.objects.filter(recipient=ta["owner"], title="Fraud warning").exists()


def test_everyone_is_accountable_for_their_actions(two):
    # Sign-ins are recorded, also wrong passwords.
    c = APIClient()
    assert c.post("/api/auth/login/", {"username": "asales", "password": "wrong-one"}, format="json").status_code == 400
    assert c.post("/api/auth/login/", {"username": "asales", "password": PW}, format="json").status_code == 200
    assert list(SignIn.objects.filter(username="asales").values_list("success", flat=True)) == [True, False]
    # A worker sees their own actions; the manager sees the whole branch, not the other branch.
    mine = two["aa"]["sales"].get("/api/history/").data["items"]
    assert mine and {i["by_id"] for i in mine} == {two["ta"]["sales"].id}
    assert any(i["kind"] == "Sign-in" for i in mine)
    branch = two["aa"]["owner"].get("/api/history/").data
    assert {i["by_id"] for i in branch["items"]} - {None} <= {u.id for u in two["ta"].values()}  # None: set up by the system
    assert two["tb"]["sales"].id not in [p["id"] for p in branch["people"]]


def test_a_closed_branch_cant_sign_in(two):
    r = two["admin"].patch(f"/api/branches/{two['b'].id}/", {"is_active": False}, format="json")
    assert r.status_code == 200
    r = APIClient().post("/api/auth/login/", {"username": "bsales", "password": PW}, format="json")
    assert r.status_code == 400 and "Mbarara branch is closed" in r.data["detail"]


def test_first_branch_takes_in_everything_recorded_before(admin):
    """A system used before branches existed keeps working: the first branch adopts all of it."""
    team = {"owner": admin, **{r: User.objects.create_user(r, password=PW, role=r, first_name=r.title()) for r in ("printer", "store", "sales")}}
    exam = full_flow({k: client_for(u) for k, u in team.items()}, team)
    r = client_for(admin).post("/api/branches/", {"name": "Head office"}, format="json")
    assert r.status_code == 201
    b = Branch.objects.get(name="Head office")
    assert Exam.unscoped.get(pk=exam["id"]).branch == b
    assert User.objects.get(username="sales").branch == b and User.objects.get(username="boss").branch is None
    assert len(client_for(User.objects.get(username="store")).get("/api/summary/store/").data["exams"]) == 1
    me = client_for(admin).get("/api/auth/me/").data
    assert me["branches"] == [{"id": b.id, "name": "Head office", "is_active": True}]


def test_manager_gets_a_pdf_of_the_branch_and_what_they_did(two):
    import io

    from openpyxl import load_workbook

    from printery.branching import use_branch
    from printery.manager_report import manager_report
    from printery.tests.test_flow import post
    aa, ta = two["aa"], two["ta"]
    post(aa["owner"], "/api/expenses/", {"date": "2026-11-21", "category": "toner", "amount": 50000, "note": "Toner"})
    post(aa["store"], "/api/cash/", {"sales": ta["sales"].id, "amount": 40000})
    h = post(aa["store"], "/api/handovers/", {"amount": 30000})
    post(aa["owner"], f"/api/handovers/{h['id']}/confirm/", {})
    paper = post(aa["owner"], "/api/paper/", {"reams": 4})
    post(aa["owner"], "/api/cancel/", {"type": "paper", "id": paper["id"], "reason": "Typed 4 instead of 2"})

    with use_branch(two["a"].id):
        r = manager_report(ta["owner"], None, None)
    m = r["mine"]
    assert r["branch"] == "Kampala" and r["role"] == "Branch manager"
    assert [x["exam"] for x in m["ordered"]] == ["S.4 Maths Mock"] and m["confirmed"][0]["amount"] == 30000
    assert m["expenses"][0]["amount"] == 50000 and m["cancelled"][0]["reason"] == "Typed 4 instead of 2" and m["cancelled"][0]["record"] == "4 reams"
    assert {s["role"] for s in r["staff"]} == {"Sales person", "Store keeper", "Printer"} and r["branch_totals"]["copies"] == 30
    assert r["branches"] == []  # only the super admin looking at every branch compares branches

    res = aa["owner"].get("/api/manager-report/?period=all")
    assert res.status_code == 200 and res.content[:4] == b"%PDF" and "manager-report-" in res["Content-Disposition"]
    wb = load_workbook(io.BytesIO(aa["owner"].get("/api/manager-report/?period=all&file=xlsx").content))
    assert wb.sheetnames[:3] == ["Summary", "Staff", "Problems found"]
    # The super admin: their own, comparing branches, or any manager's.
    wb = load_workbook(io.BytesIO(two["admin"].get("/api/manager-report/?period=all&file=xlsx").content))
    assert "By branch" in wb.sheetnames and [c.value for c in wb["By branch"]["A"]][-3:] == ["Kampala", "Mbarara", "Total"]
    res = two["admin"].get(f"/api/manager-report/?period=all&manager={ta['owner'].id}&file=xlsx")
    ws = load_workbook(io.BytesIO(res.content))["Summary"]
    assert any(c.value == "Kampala" for row in ws.iter_rows() for c in row)
    assert aa["store"].get("/api/manager-report/").status_code == 403
    assert aa["owner"].get(f"/api/manager-report/?manager={two['tb']['owner'].id}&period=all").status_code == 200  # ignored: own report
