import os, uuid, psycopg
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright
from backend import main as app
from pathlib import Path
from datetime import timedelta
import io, openpyxl

url = "postgresql://127.0.0.1:55248/postgres"
schema = "test_" + uuid.uuid4().hex
with psycopg.connect(url, autocommit=True) as db:
    db.execute("CREATE SCHEMA " + schema)
    db.execute("SET search_path TO " + schema)
    for file in (
        "database/001_initial.sql",
        "database/002_auth.sql",
        "database/003_controls.sql",
        "database/003_controls.sql",
    ):
        db.execute(Path(file).read_text())
    db.execute("""insert into persons values(1,'Админ'),(2,'Монтажник'),(3,'Бригадир');
 insert into objects values(1,'Альфа'),(2,'Бета');
 insert into object_responsibles values(1,3),(2,1);""")
os.environ["DATABASE_URL"] = url + "?options=-csearch_path%3D" + schema
app.identity = lambda request, c: int(request.headers["person"])
client = TestClient(app.app)


def call(p, method, path, body=None, status=200):
    r = client.request(method, "/api/" + path, headers={"person": str(p)}, json=body)
    assert r.status_code == status, (r.status_code, r.text)
    return r


today = app.today()


def form(h=8, days=1, o=1, p=2):
    return dict(
        person_id=p,
        object_id=o,
        hours=h,
        work_date=str(today - timedelta(days=days)),
        token=str(uuid.uuid4()),
    )


def add(data):
    return client.post("/api/entries", json=data, headers={"person": "2"}).status_code


with ThreadPoolExecutor(4) as pool:
    assert list(pool.map(add, [form()] * 4)) == [200] * 4
    assert len(call(2, "GET", "entries").json()) == 1
    assert add(form()) == 409
    assert sorted(pool.map(add, [form(12), form(12, o=2)])) == [200, 409]
print("OK concurrent replay and daily totals")
assert add(form(days=-1)) == 422
call(3, "POST", "entries", form(p=3))
call(3, "POST", "entries/3/approve", {"revision": 1}, 403)
call(1, "POST", "entries/3/approve", {"revision": 1})
call(1, "DELETE", "entries/3", {"revision": 2}, 409)
call(1, "POST", "entries/3/reject", {"revision": 2, "reason": "Проверить"})
call(3, "DELETE", "entries/3", {"revision": 3})
call(
    1,
    "POST",
    "admin/period",
    dict(closed=str(today - timedelta(days=1)), previous=None),
    409,
)
call(
    1,
    "POST",
    "admin/period",
    dict(closed=str(today - timedelta(days=2)), previous=None),
)
assert add(form(days=2)) == 409
print("OK future, self, reject, archive, closing")
with sync_playwright() as pw:
    b = pw.chromium.launch(
        executable_path=os.getenv("CHROME", "/tmp/chromium"), args=["--no-sandbox"]
    )
    lost = []

    def page(person, path="/"):
        p = b.new_page(
            viewport={"width": 375, "height": 812}, timezone_id="Europe/Moscow"
        )
        p.set_default_timeout(3000)
        p.on("pageerror", lambda e: print("JS error", e))

        def route(r):
            req = r.request
            path = req.url.split("local.test")[-1]
            res = client.request(
                req.method,
                path,
                headers={"person": str(person), "content-type": "application/json"},
                content=req.post_data,
            )
            if path == "/api/entries" and req.method == "POST" and not lost:
                lost.append(1)
                return r.abort()
            r.fulfill(
                status=res.status_code,
                content_type=res.headers.get("content-type", "text/plain"),
                body=res.content,
            )

        p.route("**/*", route)
        p.goto("https://local.test" + path)
        return p

    w = page(2)
    m = page(3)
    w.wait_for_selector("#save")
    assert w.input_value("#object") == ""
    w.select_option("#object", "1")
    w.fill("#hours", "7.5")
    w.click("#mineTab")
    w.click("#entryTab")
    assert w.input_value("#hours") == "7.5"
    w.click("#save")
    w.wait_for_selector("#error")
    print(w.inner_text("#error"))
    w.reload()
    w.wait_for_selector("#save")
    assert w.input_value("#hours") == "7.5"
    w.click("#save")
    w.wait_for_selector("article")
    assert len(call(2, "GET", "entries").json()) == 3
    m.click("#reviewTab")
    m.wait_for_selector("article")
    print(m.locator("article").first.inner_text())
    w.locator("article").first.get_by_text("Исправить").click()
    w.fill("#hours", "10")
    w.click("#save")
    w.wait_for_selector("article")
    m.locator("article").first.get_by_text("Подтвердить").click()
    m.wait_for_selector("#error")
    print(m.inner_text("#error"))
    assert not call(2, "GET", "entries").json()[0]["approved_at"]
    m.locator("article").first.get_by_text("Подтвердить").click()
    m.wait_for_timeout(200)
    assert call(2, "GET", "entries").json()[0]["approved_at"]
    a = page(1, "/admin.html")
    a.get_by_text("Сверка", exact=True).click()
    a.wait_for_selector("article")
    print("widths", [p.evaluate("document.body.scrollWidth") for p in (w, m, a)])
    b.close()
wb = openpyxl.load_workbook(io.BytesIO(call(1, "GET", "admin/export.xlsx").content))
print(wb.sheetnames)
assert wb["Табель"].max_row == 4
assert wb["Журнал"].max_row >= 9
print("PASS")
