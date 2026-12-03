# -*- coding: utf-8 -*-
"""
EM — учебная система управления исходящей почтой (ПР-11, вариант 12).

Паттерны: MVC, Front Controller, Factory Method, Strategy, Decorator.

Запуск:
    python app.py
Открыть в браузере:
    http://127.0.0.1:5000

Вход (вариант 12):  ds12 / pass12
Другие учётки:      ivanov / 123    petrov / 123    sidorov / 123
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date, timedelta

from flask import Flask, redirect, render_template_string, request, session, url_for
from markupsafe import Markup

app = Flask(__name__)
app.secret_key = "em-pr11-variant-12"


# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------

class Employee:
    def __init__(self, emp_id: int, login: str, password: str, name: str, dept: str):
        self.id = emp_id
        self.login = login
        self.password = password
        self.name = name
        self.dept = dept


class Partner:
    def __init__(self, partner_id: int, name: str):
        self.id = partner_id
        self.name = name


class OutgoingMessage:
    def __init__(
        self,
        msg_id: int,
        subject: str,
        body: str,
        creator_id: int,
        assignee_id: int,
        partner_id: int,
        created: date,
        sent: bool = False,
    ):
        self.id = msg_id
        self.subject = subject
        self.body = body
        self.creator_id = creator_id
        self.assignee_id = assignee_id
        self.partner_id = partner_id
        self.created = created
        self.sent = sent


class DataStore:
    """Простейшее хранилище вместо БД (вымышленные данные варианта 12)."""

    def __init__(self):
        self.employees = [
            Employee(12, "ds12", "pass12", "Трифонов Д.С.", "Разработка"),
            Employee(1, "ivanov", "123", "Иванов И.И.", "Разработка"),
            Employee(2, "petrov", "123", "Петров П.П.", "Разработка"),
            Employee(3, "sidorov", "123", "Сидоров С.С.", "Продажи"),
            Employee(4, "kozlov", "123", "Козлова А.Н.", "Продажи"),
        ]
        self.partners = [
            Partner(1, "ООО «Альфа-Софт»"),
            Partner(2, "ЗАО «Бета-Трейд»"),
            Partner(3, "ИП Волков М.А."),
        ]
        today = date(2026, 12, 3)
        self.messages = [
            OutgoingMessage(12, "Спецификация API v2.1", "Просим согласовать спецификацию REST API v2.1 до пятницы.", 1, 12, 1, today - timedelta(days=2)),
            OutgoingMessage(13, "Акт выполненных работ", "Направляем акт №17 за ноябрь 2026 г.", 12, 12, 2, today - timedelta(days=1)),
            OutgoingMessage(14, "Приглашение на демо", "Предлагаем провести демонстрацию модуля отчётности 10.12.2026.", 2, 12, 3, today),
            OutgoingMessage(15, "Счёт на оплату лицензий", "Счёт №441 на продление лицензий.", 1, 1, 1, today - timedelta(days=3)),
            OutgoingMessage(16, "Коммерческое предложение", "КП на внедрение CRM для отдела продаж.", 3, 3, 2, today - timedelta(days=4)),
            OutgoingMessage(17, "Напоминание о вебинаре", "Напоминаем о вебинаре 05.12.2026 в 11:00.", 4, 4, 3, today - timedelta(days=1), sent=True),
            OutgoingMessage(18, "Протокол встречи", "Протокол рабочей встречи от 01.12.2026 во вложении.", 2, 2, 1, today - timedelta(days=2)),
        ]
        self._next_id = 19

    def employee_by_login(self, login: str) -> Employee | None:
        return next((e for e in self.employees if e.login == login), None)

    def employee_by_id(self, emp_id: int) -> Employee | None:
        return next((e for e in self.employees if e.id == emp_id), None)

    def partner_by_id(self, partner_id: int) -> Partner | None:
        return next((p for p in self.partners if p.id == partner_id), None)

    def message_by_id(self, msg_id: int) -> OutgoingMessage | None:
        return next((m for m in self.messages if m.id == msg_id), None)

    def add_message(self, **kwargs) -> OutgoingMessage:
        msg = OutgoingMessage(self._next_id, **kwargs)
        self._next_id += 1
        self.messages.append(msg)
        return msg


STORE = DataStore()


# ---------------------------------------------------------------------------
# Control: CAdmin, CMsgSeeker, Strategy, Factory Method
# ---------------------------------------------------------------------------

class CAdmin:
    """Администратор пакета control: проверка регистрационного имени."""

    @staticmethod
    def authenticate(login: str, password: str) -> Employee | None:
        emp = STORE.employee_by_login(login.strip())
        if emp and emp.password == password:
            return emp
        return None


class ListStrategy(ABC):
    """Паттерн Стратегия: способ выборки исходящих сообщений."""

    name: str = ""

    @abstractmethod
    def select(self, user: Employee) -> list[OutgoingMessage]:
        raise NotImplementedError


class OwnMessagesStrategy(ListStrategy):
    name = "Мои исходящие"

    def select(self, user: Employee) -> list[OutgoingMessage]:
        return [m for m in STORE.messages if m.assignee_id == user.id and not m.sent]


class DeptMessagesStrategy(ListStrategy):
    name = "Исходящие сообщения отдела"

    def select(self, user: Employee) -> list[OutgoingMessage]:
        dept_ids = {e.id for e in STORE.employees if e.dept == user.dept}
        return [m for m in STORE.messages if m.assignee_id in dept_ids and not m.sent]


class AllUnsentStrategy(ListStrategy):
    name = "Все непосланные исходящие сообщения"

    def select(self, user: Employee) -> list[OutgoingMessage]:
        return [m for m in STORE.messages if not m.sent]


class CMsgSeeker:
    """Поиск сообщений. Стратегия подставляется снаружи."""

    def __init__(self, strategy: ListStrategy):
        self.strategy = strategy

    def find(self, user: Employee) -> list[OutgoingMessage]:
        return self.strategy.select(user)


class ViewFactory:
    """Паттерн Фабричный метод: подкласс/метод решает, какое View показать."""

    _map: dict[str, str] = {
        "login": "login",
        "own": "list",
        "dept": "list",
        "all": "list",
        "view": "view",
        "edit": "edit",
        "new": "edit",
    }

    @classmethod
    def create(cls, action: str) -> str:
        return cls._map.get(action, "list")


# ---------------------------------------------------------------------------
# Decorator: общее художественное оформление страницы
# ---------------------------------------------------------------------------

BASE_HTML = r"""
<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <title>{{ title }} — EM</title>
  <style>
    :root { --navy:#1e3a5f; --navy2:#2b5278; --line:#d7dee8; --bg:#f4f6f9; --ok:#2e7d32; --warn:#c62828; }
    * { box-sizing: border-box; }
    body { margin:0; font-family: "Segoe UI", Arial, sans-serif; background: var(--bg); color:#222; }
    header { background: var(--navy); color:#fff; padding:14px 28px; display:flex; justify-content:space-between; align-items:center; }
    header h1 { font-size:18px; margin:0; font-weight:600; }
    header .who { font-size:13px; opacity:.9; }
    nav { background: var(--navy2); padding:8px 28px; }
    nav a { color:#e8eef6; text-decoration:none; margin-right:18px; font-size:14px; }
    nav a.active, nav a:hover { text-decoration:underline; }
    main { max-width: 980px; margin: 24px auto; background:#fff; border:1px solid var(--line); padding:22px 26px 28px; }
    h2 { margin:0 0 14px; font-size:20px; color: var(--navy); }
    .hint { color:#555; font-size:13px; margin-bottom:14px; }
    table { width:100%; border-collapse:collapse; font-size:14px; }
    th, td { border:1px solid var(--line); padding:8px 10px; text-align:left; }
    th { background:#eef3f8; }
    tr:nth-child(even) td { background:#fafbfd; }
    .btn { display:inline-block; background: var(--navy); color:#fff; border:0; padding:8px 14px; cursor:pointer; font-size:14px; text-decoration:none; }
    .btn:hover { background: var(--navy2); }
    .btn.secondary { background:#607d8b; }
    .btn.ok { background: var(--ok); }
    .row-actions { margin: 14px 0; display:flex; gap:8px; flex-wrap:wrap; }
    label { display:block; margin:10px 0 4px; font-size:13px; color:#444; }
    input[type=text], input[type=password], select, textarea {
      width:100%; padding:8px; border:1px solid #b9c4d2; font-size:14px;
    }
    textarea { min-height:120px; font-family: inherit; }
    .form { max-width: 420px; }
    .form-wide { max-width: 640px; }
    .flash { padding:8px 12px; margin-bottom:12px; border:1px solid #c8e6c9; background:#e8f5e9; color: var(--ok); }
    .error { padding:8px 12px; margin-bottom:12px; border:1px solid #ffcdd2; background:#ffebee; color: var(--warn); }
    .ro { background:#f0f0f0; }
    footer { text-align:center; color:#7a8694; font-size:12px; padding:16px; }
    .badge { font-size:11px; padding:2px 6px; border-radius:3px; background:#eceff1; }
    .badge.sent { background:#c8e6c9; }
    .login-box { max-width:380px; margin: 60px auto; background:#fff; border:1px solid var(--line); padding:28px; }
    .creds { font-size:12px; color:#666; background:#f7f9fc; border:1px dashed #c5d0dc; padding:8px 10px; margin-top:12px; }
  </style>
</head>
<body>
  {% if user %}
  <header>
    <h1>EM — управление исходящей почтой</h1>
    <div class="who">{{ user.name }} · {{ user.dept }} · <a href="{{ url_for('logout') }}" style="color:#fff">Выход</a></div>
  </header>
  <nav>
    <a href="{{ url_for('ems', action='own') }}" class="{{ 'active' if action=='own' else '' }}">Мои исходящие</a>
    <a href="{{ url_for('ems', action='dept') }}" class="{{ 'active' if action=='dept' else '' }}">Исходящие сообщения отдела</a>
    <a href="{{ url_for('ems', action='all') }}" class="{{ 'active' if action=='all' else '' }}">Все непосланные</a>
    <a href="{{ url_for('emsedit', action='new') }}">Новое сообщение</a>
  </nav>
  {% else %}
  <header><h1>EM — управление исходящей почтой</h1><div class="who">итерация 2 · вариант 12</div></header>
  {% endif %}
  <main>
    {{ body|safe }}
  </main>
  <footer>Практическая работа 11 · Паттерны и Web-технология · Front Controller / MVC</footer>
</body>
</html>
"""


def decorate(title: str, body: str, user: Employee | None = None, action: str = "") -> str:
    """Паттерн Декоратор: оборачивает содержимое общим оформлением страницы."""
    return render_template_string(
        BASE_HTML,
        title=title,
        body=Markup(body),
        user=user,
        action=action,
    )


# ---------------------------------------------------------------------------
# Views (шаблоны представлений)
# ---------------------------------------------------------------------------

LOGIN_BODY = r"""
<div class="login-box">
  <h2>Регистрационное имя</h2>
  <p class="hint">Сервлет EMS (doGet / doPost). Единственная точка входа — Front Controller.</p>
  {% if error %}<div class="error">{{ error }}</div>{% endif %}
  <form method="post" action="{{ url_for('ems') }}" class="form">
    <input type="hidden" name="action" value="login">
    <label>Логин</label>
    <input type="text" name="login" value="ds12" autofocus>
    <label>Пароль</label>
    <input type="password" name="password" value="pass12">
    <div class="row-actions"><button class="btn" type="submit">Submit</button></div>
  </form>
  <div class="creds">Учётная запись варианта 12: <b>ds12 / pass12</b> (Трифонов Д.С., отдел «Разработка»).<br>
  Также: ivanov/123, petrov/123, sidorov/123</div>
</div>
"""

LIST_BODY = r"""
<h2>{{ strategy_name }}</h2>
<p class="hint">Стратегия выборки: <code>{{ strategy_class }}</code>. Контроллер: PEMS (EMS). Адрес тот же — Front Controller помнит сеанс.</p>
{% if flash %}<div class="flash">{{ flash }}</div>{% endif %}
<form method="post" action="{{ url_for('ems') }}">
  <table>
    <thead>
      <tr>
        <th></th><th>№</th><th>Тема</th><th>Исполнитель</th><th>Партнёр</th><th>Дата</th><th>Статус</th>
      </tr>
    </thead>
    <tbody>
    {% for m in rows %}
      <tr>
        <td><input type="checkbox" name="msg" value="{{ m.id }}"></td>
        <td>{{ m.id }}</td>
        <td>{{ m.subject }}</td>
        <td>{{ m.assignee }}</td>
        <td>{{ m.partner }}</td>
        <td>{{ m.created }}</td>
        <td><span class="badge {{ 'sent' if m.sent else '' }}">{{ 'отправлено' if m.sent else 'черновик' }}</span></td>
      </tr>
    {% else %}
      <tr><td colspan="7">Нет исходящих сообщений</td></tr>
    {% endfor %}
    </tbody>
  </table>
  <div class="row-actions">
    <button class="btn" type="submit" name="action" value="view">Просмотр выбранных</button>
    <button class="btn secondary" type="submit" name="action" value="send">Послать выбранные</button>
  </div>
</form>
"""

VIEW_BODY = r"""
<h2>Выбранные исходящие сообщения</h2>
<p class="hint">Просмотр выполняет сервлет EMS, переход к правке — EMSEdit с параметром msg=ID.</p>
{% for m in selected %}
  <table style="margin-bottom:16px">
    <tr><th style="width:180px">ID</th><td>{{ m.id }}</td></tr>
    <tr><th>Тема</th><td>{{ m.subject }}</td></tr>
    <tr><th>Текст</th><td>{{ m.body }}</td></tr>
    <tr><th>Создатель</th><td>{{ m.creator }}</td></tr>
    <tr><th>Исполнитель</th><td>{{ m.assignee }}</td></tr>
    <tr><th>Партнёр</th><td>{{ m.partner }}</td></tr>
    <tr><th>Дата создания</th><td>{{ m.created }}</td></tr>
    <tr><th>Modify</th><td><a href="{{ url_for('emsedit', action='edit', msg=m.id) }}">редактировать msg={{ m.id }}</a></td></tr>
  </table>
{% endfor %}
<h2>Список исходящих (как на главной)</h2>
<table>
  <thead><tr><th>№</th><th>Тема</th><th>Исполнитель</th><th>Партнёр</th><th>Дата</th></tr></thead>
  <tbody>
  {% for m in rows %}
    <tr><td>{{ m.id }}</td><td>{{ m.subject }}</td><td>{{ m.assignee }}</td><td>{{ m.partner }}</td><td>{{ m.created }}</td></tr>
  {% endfor %}
  </tbody>
</table>
<p class="row-actions"><a class="btn secondary" href="{{ url_for('ems', action='own') }}">Назад к списку</a></p>
"""

EDIT_BODY = r"""
<h2>{{ 'Новое исходящее сообщение' if is_new else 'Редактирование исходящего сообщения' }}</h2>
<p class="hint">Сервлет EMSEdit. Поля Creator и Creation Date неизменяемые.</p>
{% if flash %}<div class="flash">{{ flash }}</div>{% endif %}
<form method="post" action="{{ url_for('emsedit') }}" class="form-wide">
  <input type="hidden" name="action" value="{{ 'create' if is_new else 'update' }}">
  {% if not is_new %}<input type="hidden" name="msg" value="{{ m.id }}">{% endif %}
  <label>Тема</label>
  <input type="text" name="subject" value="{{ m.subject }}">
  <label>Текст</label>
  <textarea name="body">{{ m.body }}</textarea>
  <label>Исполнитель</label>
  <select name="assignee_id">
    {% for e in employees %}
      <option value="{{ e.id }}" {{ 'selected' if e.id == m.assignee_id else '' }}>{{ e.name }} ({{ e.dept }})</option>
    {% endfor %}
  </select>
  <label>Деловой партнёр</label>
  <select name="partner_id">
    {% for p in partners %}
      <option value="{{ p.id }}" {{ 'selected' if p.id == m.partner_id else '' }}>{{ p.name }}</option>
    {% endfor %}
  </select>
  <label>Создатель (неизменяемое)</label>
  <input class="ro" type="text" value="{{ creator_name }}" readonly>
  <label>Дата создания (неизменяемое)</label>
  <input class="ro" type="text" value="{{ m.created }}" readonly>
  <div class="row-actions">
    <button class="btn ok" type="submit">{{ 'Create' if is_new else 'Update' }}</button>
    <a class="btn secondary" href="{{ url_for('ems', action='own') }}">Отмена</a>
  </div>
</form>
"""


def _row(m: OutgoingMessage) -> dict:
    assignee = STORE.employee_by_id(m.assignee_id)
    creator = STORE.employee_by_id(m.creator_id)
    partner = STORE.partner_by_id(m.partner_id)
    return {
        "id": m.id,
        "subject": m.subject,
        "body": m.body,
        "assignee": assignee.name if assignee else "—",
        "assignee_id": m.assignee_id,
        "creator": creator.name if creator else "—",
        "creator_id": m.creator_id,
        "partner": partner.name if partner else "—",
        "partner_id": m.partner_id,
        "created": m.created.isoformat(),
        "sent": m.sent,
    }


def current_user() -> Employee | None:
    uid = session.get("emp_id")
    return STORE.employee_by_id(uid) if uid else None


def require_user() -> Employee | None:
    return current_user()


STRATEGIES: dict[str, ListStrategy] = {
    "own": OwnMessagesStrategy(),
    "dept": DeptMessagesStrategy(),
    "all": AllUnsentStrategy(),
}


# ---------------------------------------------------------------------------
# Front Controller: PEMS (EMS) и PEMSEdit (EMSEdit)
# ---------------------------------------------------------------------------

@app.get("/")
def index():
    """Единственная точка входа: перенаправляет в контроллер запросов EMS."""
    return redirect(url_for("ems"))


@app.route("/ems", methods=["GET", "POST"])
def ems():
    """
    PEMS / EMS — Front Controller.
    GET  (doGet)  — экран регистрационного имени либо список сообщений.
    POST (doPost) — проверка логина, просмотр, отправка.
    """
    user = current_user()
    action = request.values.get("action") or ("own" if user else "login")

    if request.method == "GET" and not user:
        body = render_template_string(LOGIN_BODY, error=None)
        return decorate("Регистрационное имя", body)

    if action == "login" and request.method == "POST":
        emp = CAdmin.authenticate(request.form.get("login", ""), request.form.get("password", ""))
        if not emp:
            body = render_template_string(LOGIN_BODY, error="Неверное регистрационное имя или пароль")
            return decorate("Регистрационное имя", body)
        session["emp_id"] = emp.id
        return redirect(url_for("ems", action="own"))

    if not user:
        return redirect(url_for("ems"))

    if action == "send":
        ids = request.form.getlist("msg")
        n = 0
        for raw in ids:
            msg = STORE.message_by_id(int(raw))
            if msg and not msg.sent:
                msg.sent = True
                n += 1
        return _render_list(user, "own", flash=f"Отправлено сообщений: {n}")

    if action == "view":
        ids = [int(x) for x in request.values.getlist("msg")]
        if not ids:
            return _render_list(user, "own", flash="Отметьте хотя бы одно сообщение")
        selected = [_row(STORE.message_by_id(i)) for i in ids if STORE.message_by_id(i)]
        rows = [_row(m) for m in OwnMessagesStrategy().select(user)]
        body = render_template_string(VIEW_BODY, selected=selected, rows=rows)
        return decorate("Выбранные исходящие", body, user, "view")

    view_name = ViewFactory.create(action)
    if view_name == "list":
        key = action if action in STRATEGIES else "own"
        return _render_list(user, key)

    return _render_list(user, "own")


def _render_list(user: Employee, key: str, flash: str | None = None):
    strategy = STRATEGIES[key]
    seeker = CMsgSeeker(strategy)
    rows = [_row(m) for m in seeker.find(user)]
    body = render_template_string(
        LIST_BODY,
        rows=rows,
        strategy_name=strategy.name,
        strategy_class=strategy.__class__.__name__,
        flash=flash,
    )
    return decorate(strategy.name, body, user, key)


@app.route("/emsedit", methods=["GET", "POST"])
def emsedit():
    """PEMSEdit / EMSEdit — просмотр/редактирование и создание исходящих."""
    user = current_user()
    if not user:
        return redirect(url_for("ems"))

    action = request.values.get("action") or "edit"

    if action == "update" and request.method == "POST":
        msg = STORE.message_by_id(int(request.form["msg"]))
        if msg:
            msg.subject = request.form.get("subject", msg.subject)
            msg.body = request.form.get("body", msg.body)
            msg.assignee_id = int(request.form.get("assignee_id", msg.assignee_id))
            msg.partner_id = int(request.form.get("partner_id", msg.partner_id))
        return redirect(url_for("ems", action="own"))

    if action == "create" and request.method == "POST":
        STORE.add_message(
            subject=request.form.get("subject") or "Без темы",
            body=request.form.get("body") or "",
            creator_id=user.id,
            assignee_id=int(request.form.get("assignee_id", user.id)),
            partner_id=int(request.form.get("partner_id", 1)),
            created=date.today(),
        )
        return redirect(url_for("ems", action="own"))

    if action == "new":
        blank = OutgoingMessage(0, "", "", user.id, user.id, 1, date.today())
        body = render_template_string(
            EDIT_BODY,
            m=_row(blank),
            is_new=True,
            employees=STORE.employees,
            partners=STORE.partners,
            creator_name=user.name,
            flash=None,
        )
        return decorate("Новое сообщение", body, user, "new")

    msg_id = int(request.values.get("msg", "0"))
    msg = STORE.message_by_id(msg_id)
    if not msg:
        return redirect(url_for("ems", action="own"))
    body = render_template_string(
        EDIT_BODY,
        m=_row(msg),
        is_new=False,
        employees=STORE.employees,
        partners=STORE.partners,
        creator_name=STORE.employee_by_id(msg.creator_id).name,
        flash=None,
    )
    return decorate("Редактирование", body, user, "edit")


@app.get("/logout")
def logout():
    session.clear()
    return redirect(url_for("ems"))


if __name__ == "__main__":
    print("EM: http://127.0.0.1:5000   вход ds12 / pass12")
    app.run(host="127.0.0.1", port=5000, debug=False)
