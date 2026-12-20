import os, hashlib, hmac, secrets
from datetime import date
from decimal import Decimal
import psycopg
from psycopg.rows import dict_row
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

app = FastAPI()


def db():
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)


def identity(request,c):
    return preview.viewer(request,c,session_owner(request,c))


def session_owner(request, c):
    token = request.cookies.get("session", "")
    r = c.execute(
        "SELECT person_id FROM sessions WHERE token_hash=%s AND expires_at>now()",
        (hashlib.sha256(token.encode()).hexdigest(),),
    ).fetchone()
    if not r:
        raise HTTPException(401, "Войдите в систему")
    return r["person_id"]


class Login(BaseModel):
    username: str
    password: str


class Entry(BaseModel):
    person_id: int
    object_id: int
    work_date: date
    hours: Decimal = Field(gt=0, le=24, max_digits=4, decimal_places=2)


@app.post("/api/login")
def login(v: Login, response: Response):
    with db() as c:
        r = c.execute(
            "SELECT * FROM accounts WHERE username=%s", (v.username,)
        ).fetchone()
        if not r or not hmac.compare_digest(
            r["password_hash"],
            hashlib.scrypt(
                v.password.encode(), salt=bytes.fromhex(r["salt"]), n=16384, r=8, p=1
            ).hex(),
        ):
            raise HTTPException(401, "Неверный логин или пароль")
        t = secrets.token_urlsafe(32)
        c.execute(
            "INSERT INTO sessions(token_hash,person_id,expires_at) VALUES(%s,%s,now()+interval '7 days')",
            (hashlib.sha256(t.encode()).hexdigest(), r["person_id"]),
        )
        response.set_cookie(
            "session",
            t,
            httponly=True,
            secure=os.getenv("COOKIE_SECURE", "true") == "true",
            samesite="strict",
            max_age=604800,
        )
        return {"ok": True}


@app.post("/api/logout")
def logout(request: Request, response: Response):
    with db() as c:
        c.execute(
            "DELETE FROM sessions WHERE token_hash=%s",
            (hashlib.sha256(request.cookies.get("session", "").encode()).hexdigest(),),
        )
    response.delete_cookie("session")
    return {"ok": True}


@app.get("/api/context")
def context(request: Request):
    with db() as c:
        p = identity(request, c)
        managed = []
        return {
            "closed": c.execute("SELECT closed FROM sheet_policy").fetchone()["closed"],
            "can_preview":p==1,
            "has_view_key":bool(p==1 and c.execute("SELECT 1 FROM view_key WHERE owner_id=1 AND digest IS NOT NULL").fetchone()),
            "view_only":bool(request.headers.get("X-View-Only")),
            "me": c.execute("SELECT * FROM persons WHERE id=%s", (p,)).fetchone(),
            "objects": [o for o in teams.catalog(c,p) if not o["closed"]],
            "managed": [r["object_id"] for r in managed],
            "people": (
                c.execute("SELECT * FROM persons ORDER BY full_name").fetchall()
                if managed or p == 1
                else []
            ),
        }


@app.get("/api/entries")
def entries(request: Request, review: bool = False):
    with db() as c:
        p = identity(request, c)
        return c.execute(
            "SELECT t.*,p.full_name,o.name AS object_name,d.started,d.ended,d.pause,d.reviewer,d.note FROM timesheet t JOIN persons p ON p.id=t.person_id JOIN objects o ON o.id=t.object_id LEFT JOIN crew_details d ON d.entry=t.id WHERE t.deleted_at IS NULL AND "
            + ("%s=1" if review else "t.person_id=%s")
            + " ORDER BY work_date DESC,t.id DESC",
            (p,),
        ).fetchall()


from datetime import datetime, timezone, timedelta
from uuid import UUID
from psycopg.types.json import Jsonb
from fastapi.encoders import jsonable_encoder


def today():
    return datetime.now(timezone(timedelta(hours=3))).date()


def lock(c):
    # Serialize short mutations, including closure and all day-total checks.
    return c.execute(
        "SELECT closed FROM sheet_policy WHERE singleton FOR UPDATE"
    ).fetchone()["closed"]


def log_change(c, p, action, before, after):
    c.execute(
        "INSERT INTO sheet_log(actor,action,before_data,after_data) VALUES(%s,%s,%s,%s)",
        (p, action, Jsonb(jsonable_encoder(before)), Jsonb(jsonable_encoder(after))),
    )
    return {"ok": True}


def check_day(day, closed):
    if closed and day <= closed:
        raise HTTPException(409, "Этот период закрыт")
    if day > today():
        raise HTTPException(422, "Нельзя внести часы за будущую дату")


def review(c, p, o):
    return p == 1


def current(c, entry_id, revision, closed):
    row = c.execute(
        "SELECT * FROM timesheet WHERE id=%s AND deleted_at IS NULL FOR UPDATE",
        (entry_id,),
    ).fetchone()
    if not row or row["revision"] != revision:
        raise HTTPException(
            409, "Запись изменилась. Обновите список и проверьте часы заново."
        )
    check_day(row["work_date"], closed)
    return row


def validate(c, v, closed, exclude=None):
    check_day(v.work_date, closed)
    if not c.execute(
        "SELECT 1 FROM persons,objects WHERE persons.id=%s AND objects.id=%s",
        (v.person_id, v.object_id),
    ).fetchone():
        raise HTTPException(400, "Проверьте сотрудника и объект")
    total = c.execute(
        "SELECT coalesce(sum(hours),0) AS hours FROM timesheet WHERE person_id=%s AND work_date=%s AND deleted_at IS NULL AND id IS DISTINCT FROM %s",
        (v.person_id, v.work_date, exclude),
    ).fetchone()["hours"]
    if total + v.hours > 24:
        raise HTTPException(
            409,
            f"Уже внесено {total} ч. За сутки можно указать до 24 ч по всем объектам.",
        )


class NewEntry(Entry):
    token: UUID
    confirm_duplicate: bool = False


class EditEntry(Entry):
    revision: int
    confirm_duplicate: bool = False
    started: datetime | None = None
    ended: datetime | None = None
    pause: int | None = Field(default=None, ge=0, lt=1440)


class Decision(BaseModel):
    revision: int
    reason: str = Field(default="", max_length=500)


@app.post("/api/entries")
def add(v: NewEntry, request: Request):
    with db() as c:
        p = identity(request, c)
        closed = lock(c)
        payload = v.model_dump(mode="json", exclude={"token", "confirm_duplicate"})
        old = c.execute(
            "SELECT payload FROM sheet_requests WHERE actor=%s AND token=%s",
            (p, v.token),
        ).fetchone()
        if old:
            if old["payload"] != payload:
                raise HTTPException(409, "Отправка уже обработана. Сверьте табель.")
            return {"ok": True, "replay": True}
        teams.authorize(c,p,v.person_id,v.object_id,"write")
        validate(c, v, closed)
        if (
            not v.confirm_duplicate
            and c.execute(
                "SELECT 1 FROM timesheet WHERE person_id=%s AND object_id=%s AND work_date=%s AND hours=%s AND deleted_at IS NULL LIMIT 1",
                (v.person_id, v.object_id, v.work_date, v.hours),
            ).fetchone()
        ):
            raise HTTPException(
                409,
                {
                    "code": "duplicate",
                    "message": "Такие часы уже есть у сотрудника на этом объекте за выбранный день. Добавить ещё одну запись?",
                },
            )
        row = c.execute(
            "INSERT INTO timesheet(person_id,object_id,work_date,hours,created_by) VALUES(%s,%s,%s,%s,%s) RETURNING *",
            (v.person_id, v.object_id, v.work_date, v.hours, p),
        ).fetchone()
        c.execute(
            "INSERT INTO sheet_requests VALUES(%s,%s,%s,%s)",
            (p, v.token, Jsonb(payload), row["id"]),
        )
        return log_change(c, p, "Создание", None, row)


@app.put("/api/entries/{entry_id}")
def edit(entry_id: int, v: EditEntry, request: Request):
    with db() as c:
        p = identity(request, c)
        closed = lock(c)
        r = current(c, entry_id, v.revision, closed)
        if p != v.person_id or r["person_id"] != p or r["approved_at"]:
            raise HTTPException(403)
        teams.authorize(c,p,p,v.object_id,"write")
        detail = c.execute("SELECT * FROM crew_details WHERE entry=%s FOR UPDATE",(entry_id,)).fetchone()
        if v.started is not None or v.ended is not None or v.pause is not None:
            start,end,pause=v.started,v.ended,v.pause
            if (not start or not end or pause is None or not start.tzinfo or not end.tzinfo
                or not start<end<=datetime.now(timezone.utc) or end-start>timedelta(hours=24)
                or start.astimezone(teams.MSK).date()!=v.work_date):
                raise HTTPException(422,"Проверьте начало, окончание и дату смены")
            calculated=round(Decimal(str((end-start).total_seconds()-60*pause))/3600,2)
            if calculated<=0 or v.hours!=calculated:
                raise HTTPException(422,"Часы должны совпадать с интервалом за вычетом перерыва")
            if c.execute("""SELECT 1 FROM crew_details d JOIN timesheet t ON t.id=d.entry
                WHERE t.person_id=%s AND t.deleted_at IS NULL AND t.id<>%s
                AND d.started<%s AND d.ended>%s
                UNION ALL SELECT 1 FROM crew_runs WHERE worker=%s AND started<%s LIMIT 1""",
                (p,entry_id,end,start,p,end)).fetchone():
                raise HTTPException(409,"Смена пересекается с другими записями или активным таймером")
        elif detail and detail["started"] and v.work_date!=r["work_date"]:
            raise HTTPException(422,"Для изменения даты укажите уточнённый интервал смены")
        validate(c, v, closed, entry_id)
        if not v.confirm_duplicate and c.execute("""SELECT 1 FROM timesheet
            WHERE person_id=%s AND object_id=%s AND work_date=%s AND hours=%s
            AND deleted_at IS NULL AND id<>%s LIMIT 1""",
            (v.person_id,v.object_id,v.work_date,v.hours,entry_id)).fetchone():
            raise HTTPException(409,{"code":"duplicate","message":"После исправления появится такая же запись. Подтвердить осознанное дублирование?"})
        # Keep the original measured interval on total-only corrections and log both versions.
        # An explicit interval correction changes the interval atomically with the hours.
        if v.started is not None:
            c.execute("""INSERT INTO crew_details(entry,started,ended,pause,starter) VALUES(%s,%s,%s,%s,%s)
                ON CONFLICT(entry) DO UPDATE SET started=excluded.started,ended=excluded.ended,pause=excluded.pause,reviewer=NULL""",
                (entry_id,v.started,v.ended,v.pause,p))
        else:
            c.execute("UPDATE crew_details SET reviewer=NULL WHERE entry=%s",(entry_id,))
        row = c.execute(
            "UPDATE timesheet SET object_id=%s,work_date=%s,hours=%s,reason=NULL,revision=revision+1 WHERE id=%s RETURNING *",
            (v.object_id, v.work_date, v.hours, entry_id),
        ).fetchone()
        after_detail=c.execute("SELECT * FROM crew_details WHERE entry=%s",(entry_id,)).fetchone()
        return log_change(c, p, "Исправление", {**r,"crew_details":detail}, {**row,"crew_details":after_detail})


class ApprovalItem(BaseModel):
    id: int = Field(gt=0)
    revision: int


class ApprovalList(BaseModel):
    items: list[ApprovalItem] = Field(min_length=1, max_length=500)


def approve_record(c, actor, record):
    if not review(c, actor, record["object_id"]) or (actor == record["person_id"] and actor != 1):
        raise HTTPException(403, "Нет прав на подтверждение записи")
    if record["approved_at"] or record["reason"]:
        raise HTTPException(409, "Запись не ожидает проверки")
    row = c.execute(
        "UPDATE timesheet SET revision=revision+1, approved_at=now(), approved_by=%s WHERE id=%s RETURNING *",
        (actor, record["id"]),
    ).fetchone()
    return log_change(c, actor, "Подтверждение", record, row)


@app.post("/api/entries/approve-selected")
def approve_selected(v: ApprovalList, request: Request):
    with db() as c:
        actor = identity(request, c)
        if actor != 1 or request.headers.get("X-View-Only"):
            raise HTTPException(403, "Только для администратора")
        if len({item.id for item in v.items}) != len(v.items):
            raise HTTPException(422, "Запись выбрана дважды")
        closed = lock(c)
        records = [current(c, x.id, x.revision, closed) for x in v.items]
        for record in records:
            approve_record(c, actor, record)
        return {"count": len(records)}


@app.post("/api/entries/{entry_id}/approve")
@app.post("/api/entries/{entry_id}/reject")
@app.delete("/api/entries/{entry_id}")
def decide(entry_id: int, v: Decision, request: Request):
    with db() as c:
        p = identity(request, c)
        r = current(c, entry_id, v.revision, lock(c))
        own = r["person_id"] == p
        manager = review(c, p, r["object_id"])
        if request.method == "DELETE":
            if r["approved_at"]:
                raise HTTPException(409, "Сначала верните запись на исправление")
            if not (own or manager):
                raise HTTPException(403)
            action, change = "Удаление", "deleted_at=now()"
        else:
            if not manager or (own and p != 1):
                raise HTTPException(403, "Нет прав на подтверждение или возврат записи")
            if request.url.path.endswith("/approve"):
                return approve_record(c, p, r)
            else:
                if not v.reason.strip():
                    raise HTTPException(422, "Укажите причину возврата")
                action, change = (
                    "Возврат",
                    "approved_at=NULL,approved_by=NULL,reason=%(reason)s",
                )
        row = c.execute(
            "UPDATE timesheet SET revision=revision+1,"
            + change
            + " WHERE id=%(id)s RETURNING *",
            dict(actor=p, reason=v.reason.strip(), id=entry_id),
        ).fetchone()
        if action=="Возврат":
            c.execute("UPDATE crew_details SET reviewer=NULL WHERE entry=%s",(entry_id,))
        return log_change(c, p, action, r, row)


class Period(BaseModel):
    closed: date | None
    previous: date | None


@app.post("/api/admin/period")
def period(v: Period, request: Request):
    with db() as c:
        p = require_admin(request, c)
        old = lock(c)
        if old != v.previous:
            raise HTTPException(409, "Период изменился. Обновите страницу.")
        if v.closed and v.closed >= today():
            raise HTTPException(422, "Можно закрыть только завершённые дни")
        if c.execute(
            "SELECT 1 FROM timesheet WHERE deleted_at IS NULL AND approved_at IS NULL AND work_date<=%s LIMIT 1",
            (v.closed,),
        ).fetchone():
            raise HTTPException(409, "Есть непроверенные часы за этот период")
        if v.closed and c.execute("SELECT 1 FROM crew_runs WHERE (started AT TIME ZONE 'Europe/Moscow')::date<=%s UNION ALL SELECT 1 FROM crew_disputes WHERE resolved IS NULL AND (started AT TIME ZONE 'Europe/Moscow')::date<=%s LIMIT 1",(v.closed,v.closed)).fetchone():
            raise HTTPException(409,"За период есть открытые или спорные смены")
        c.execute("UPDATE sheet_policy SET closed=%s", (v.closed,))
        return log_change(
            c, p, "Граница периода", {"closed": old}, {"closed": v.closed}
        )


@app.get("/api/admin/control")
def dashboard(day: date, request: Request):
    with db() as c:
        require_admin(request, c)
        return dict(
            closed=c.execute("SELECT closed FROM sheet_policy").fetchone()["closed"],
            people=c.execute(
                """SELECT p.full_name,count(t.id) n,coalesce(sum(t.hours),0) hours,
   count(t.id) FILTER(WHERE approved_at IS NULL) pending FROM persons p LEFT JOIN timesheet t
   ON p.id=t.person_id AND work_date=%s AND deleted_at IS NULL GROUP BY p.id ORDER BY hours,p.full_name""",
                (day,),
            ).fetchall(),
            history=c.execute(
                "SELECT l.*,p.full_name FROM sheet_log l JOIN persons p ON p.id=l.actor ORDER BY l.id DESC LIMIT 100"
            ).fetchall(),
        )


# Administrative endpoints: restricted to the owner account.
class AdminName(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class AdminAccount(BaseModel):
    person_id: int
    username: str = Field(min_length=2, max_length=80)
    password: str = Field(min_length=12, max_length=256)


class AdminAccess(BaseModel):
    person_id: int
    object_id: int
    enabled: bool


def require_admin(request, c):
    p = identity(request, c)
    if p != 1:
        raise HTTPException(403, "Только администратор")
    return p


@app.get("/api/admin")
def admin_data(request: Request):
    with db() as c:
        require_admin(request, c)
        return {
            "people": c.execute(
                "SELECT id,full_name FROM persons ORDER BY id"
            ).fetchall(),
            "objects": c.execute("SELECT id,name FROM objects ORDER BY id").fetchall(),
            "accounts": c.execute(
                "SELECT person_id,username FROM accounts ORDER BY person_id"
            ).fetchall(),
            "access": c.execute(
                "SELECT worker AS person_id,site AS object_id FROM crew_members WHERE lead ORDER BY worker,site"
            ).fetchall(),
        }


@app.post("/api/admin/people")
def admin_person(v: AdminName, request: Request):
    with db() as c:
        require_admin(request, c)
        if not v.name.strip():
            raise HTTPException(400, "Введите ФИО")
        return c.execute(
            "INSERT INTO persons(full_name) VALUES(%s) RETURNING id", (v.name.strip(),)
        ).fetchone()


@app.put("/api/admin/people/{pid}")
def admin_person_edit(pid: int, v: AdminName, request: Request):
    with db() as c:
        require_admin(request, c)
        if not v.name.strip():
            raise HTTPException(400, "Введите ФИО")
        if not c.execute(
            "UPDATE persons SET full_name=%s WHERE id=%s RETURNING id",
            (v.name.strip(), pid),
        ).fetchone():
            raise HTTPException(404)
        return {"ok": True}


@app.post("/api/admin/objects")
def admin_object(v: AdminName, request: Request):
    with db() as c:
        p = require_admin(request, c)
        name = v.name.strip()
        if not name:
            raise HTTPException(400, "Введите название")
        lock(c)
        if c.execute("SELECT 1 FROM objects WHERE lower(btrim(name))=lower(%s) LIMIT 1", (name,)).fetchone():
            raise HTTPException(409, "Объект с таким названием уже существует. Выберите его или уточните название.")
        created = c.execute(
            "INSERT INTO objects(name) VALUES(%s) RETURNING id", (name,)
        ).fetchone()
        log_change(c,p,"Создание объекта",None,{"id":created["id"],"name":name})
        return created


@app.put("/api/admin/objects/{oid}")
def admin_object_edit(oid: int, v: AdminName, request: Request):
    with db() as c:
        require_admin(request, c)
        if not v.name.strip():
            raise HTTPException(400, "Введите название")
        if not c.execute(
            "UPDATE objects SET name=%s WHERE id=%s RETURNING id", (v.name.strip(), oid)
        ).fetchone():
            raise HTTPException(404)
        return {"ok": True}


@app.post("/api/admin/accounts")
def admin_account(v: AdminAccount, request: Request):
    with db() as c:
        require_admin(request, c)
        if not c.execute(
            "SELECT 1 FROM persons WHERE id=%s", (v.person_id,)
        ).fetchone():
            raise HTTPException(404)
        u = v.username.strip()
        if len(u) < 2:
            raise HTTPException(400, "Введите логин")
        if c.execute(
            "SELECT 1 FROM accounts WHERE username=%s AND person_id<>%s",
            (u, v.person_id),
        ).fetchone():
            raise HTTPException(409, "Логин занят")
        salt = secrets.token_bytes(16)
        digest = hashlib.scrypt(v.password.encode(), salt=salt, n=16384, r=8, p=1).hex()
        c.execute(
            "INSERT INTO accounts(person_id,username,salt,password_hash) VALUES(%s,%s,%s,%s) ON CONFLICT(person_id) DO UPDATE SET username=excluded.username,salt=excluded.salt,password_hash=excluded.password_hash",
            (v.person_id, u, salt.hex(), digest),
        )
        c.execute("DELETE FROM sessions WHERE person_id=%s", (v.person_id,))
        return {"ok": True}


@app.post("/api/admin/access")
def admin_access(v: AdminAccess, request: Request):
    with db() as c:
        require_admin(request, c)
        if (
            not c.execute(
                "SELECT 1 FROM persons WHERE id=%s", (v.person_id,)
            ).fetchone()
            or not c.execute(
                "SELECT 1 FROM objects WHERE id=%s", (v.object_id,)
            ).fetchone()
        ):
            raise HTTPException(404)
        raise HTTPException(409,"Используйте раздел Бригада")

@app.get("/api/admin/export.xlsx")
def admin_export(request: Request):
    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    with db() as c:
        c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        require_admin(request, c)
        datasets = [
            (
                "Журнал",
                ["Дата", "Автор", "Действие", "До", "После"],
                "SELECT at_time,full_name,action,before_data::text,after_data::text FROM sheet_log JOIN persons ON persons.id=actor ORDER BY sheet_log.id",
            ),
            (
                "Табель",
                [
                    "ID",
                    "Дата",
                    "ID сотрудника",
                    "ФИО",
                    "ID объекта",
                    "Объект",
                    "Часы",
                    "Статус",
                    "Кто внёс",
                    "Кто подтвердил",
                    "Дата подтверждения",
                ],
                "SELECT t.id,t.work_date,t.person_id,p.full_name,t.object_id,o.name,t.hours,CASE WHEN t.reason IS NOT NULL THEN 'Возвращено' WHEN t.approved_at IS NULL THEN 'Ожидает' ELSE 'Подтверждено' END,cr.full_name,ap.full_name,t.approved_at FROM timesheet t JOIN persons p ON p.id=t.person_id JOIN objects o ON o.id=t.object_id LEFT JOIN persons cr ON cr.id=t.created_by LEFT JOIN persons ap ON ap.id=t.approved_by WHERE t.deleted_at IS NULL ORDER BY t.work_date,t.id",
            ),
            (
                "Сотрудники",
                ["ID", "ФИО"],
                "SELECT id,full_name FROM persons ORDER BY id",
            ),
            ("Объекты", ["ID", "Объект"], "SELECT id,name FROM objects ORDER BY id"),
            (
                "Сводка",
                [
                    "ID сотрудника",
                    "ФИО",
                    "ID объекта",
                    "Объект",
                    "Всего часов",
                    "Подтверждено",
                    "Ожидает",
                ],
                "SELECT p.id,p.full_name,o.id,o.name,coalesce(sum(t.hours) FILTER(WHERE t.reason IS NULL),0),coalesce(sum(t.hours) FILTER(WHERE t.approved_at IS NOT NULL),0),coalesce(sum(t.hours) FILTER(WHERE t.approved_at IS NULL AND t.reason IS NULL),0) FROM timesheet t JOIN persons p ON p.id=t.person_id JOIN objects o ON o.id=t.object_id WHERE t.deleted_at IS NULL GROUP BY p.id,p.full_name,o.id,o.name ORDER BY p.full_name,o.name",
            ),
        ]
        wb = Workbook()
        wb.remove(wb.active)
        for title, headers, sql in datasets[1:] + datasets[:1]:
            ws = wb.create_sheet(title)
            ws.append(headers)
            for row in c.execute(sql).fetchall():
                vals = []
                for v in row.values():
                    if hasattr(v, "tzinfo") and v.tzinfo is not None:
                        v = v.isoformat()
                    vals.append(v)
                ws.append(vals)
                for cell in ws[ws.max_row]:
                    if isinstance(cell.value, str):
                        cell.data_type = "s"
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
            for cell in ws[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="24364B")
            for col in ws.columns:
                ws.column_dimensions[get_column_letter(col[0].column)].width = min(
                    45, max(13, max(len(str(x.value or "")) for x in col) + 3)
                )
        buf = BytesIO()
        wb.save(buf)
        return Response(
            buf.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": "attachment; filename=GK-timesheet-"
                + date.today().isoformat()
                + ".xlsx",
                "Cache-Control": "no-store",
            },
        )


from . import teams, rates, week, preview, wallet

app.mount(
    "/",
    StaticFiles(
        directory=os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "..", "frontend"
        ),
        html=True,
    ),
    name="frontend",
)
