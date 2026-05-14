from fastapi import FastAPI, Request, Form, Depends, UploadFile, File, HTTPException, Query
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy.orm import Session
from sqlalchemy import func, or_
import csv
import io
import os
import math

from app.database import engine, Base, get_db
from app import models
from app.auth import get_user_by_username, create_user, verify_password, hash_password

Base.metadata.create_all(bind=engine)
os.makedirs("uploads", exist_ok=True)

app = FastAPI(title="CRM System")
app.add_middleware(SessionMiddleware, secret_key="supersecret-key-12345")

def get_current_user(request: Request, db: Session = Depends(get_db)):
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    return db.query(models.User).filter(models.User.id == user_id).first()

def render_page(content: str, request: Request) -> str:
    nav_links = '<a class="nav-link" href="/login">Вход</a><a class="nav-link" href="/register">Регистрация</a>'
    if request.session.get("user_id"):
        nav_links = '<a class="nav-link" href="/dashboard">Дашборд</a><a class="nav-link" href="/stats">Статистика</a><a class="nav-link" href="/profile">Профиль</a><a class="nav-link" href="/logout">Выйти</a>'
    return f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>CRM</title>
        <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css" rel="stylesheet">
        <style>
            .pagination {{ margin-top: 20px; }}
            .search-form {{ margin-bottom: 20px; }}
        </style>
    </head>
    <body>
    <nav class="navbar navbar-expand-lg navbar-dark bg-dark">
        <div class="container">
            <a class="navbar-brand" href="/">CRM</a>
            <div class="navbar-nav ms-auto">{nav_links}</div>
        </div>
    </nav>
    <div class="container mt-4">{content}</div>
    </body>
    </html>
    """

@app.get("/")
def root(request: Request):
    return HTMLResponse(content=render_page("<h1>Добро пожаловать в CRM</h1>", request))

html_register = """
<h2>Регистрация</h2>
{error}
<form method="post">
    <div class="mb-3"><input class="form-control" type="text" name="username" placeholder="Логин" required></div>
    <div class="mb-3"><input class="form-control" type="email" name="email" placeholder="Email" required></div>
    <div class="mb-3"><input class="form-control" type="password" name="password" placeholder="Пароль" required></div>
    <button class="btn btn-primary" type="submit">Зарегистрироваться</button>
</form>
<p class="mt-3">Уже есть аккаунт? <a href="/login">Войти</a></p>
"""

@app.get("/register", response_class=HTMLResponse)
def register_form(request: Request):
    return HTMLResponse(content=render_page(html_register.format(error=""), request))

@app.post("/register")
def register(request: Request, username: str = Form(...), email: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    existing = get_user_by_username(db, username)
    if existing:
        error = '<div class="alert alert-danger">Логин занят</div>'
        return HTMLResponse(content=render_page(html_register.format(error=error), request))
    create_user(db, username, email, password)
    return RedirectResponse("/login", status_code=303)

html_login = """
<h2>Вход</h2>
{error}
<form method="post">
    <div class="mb-3"><input class="form-control" type="text" name="username" placeholder="Логин" required></div>
    <div class="mb-3"><input class="form-control" type="password" name="password" placeholder="Пароль" required></div>
    <button class="btn btn-primary" type="submit">Войти</button>
</form>
<p class="mt-3">Нет аккаунта? <a href="/register">Зарегистрироваться</a></p>
"""

@app.get("/login", response_class=HTMLResponse)
def login_form(request: Request):
    return HTMLResponse(content=render_page(html_login.format(error=""), request))

@app.post("/login")
def login(request: Request, username: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    user = get_user_by_username(db, username)
    if not user or not verify_password(password, user.hashed_password):
        error = '<div class="alert alert-danger">Неверный логин или пароль</div>'
        return HTMLResponse(content=render_page(html_login.format(error=error), request))
    request.session["user_id"] = user.id
    request.session["username"] = user.username
    return RedirectResponse("/dashboard", status_code=303)

html_profile = """
<h2>Профиль пользователя: {username}</h2>
{message}
<form method="post" action="/profile/change-password">
    <div class="mb-3"><input class="form-control" type="password" name="old_password" placeholder="Старый пароль" required></div>
    <div class="mb-3"><input class="form-control" type="password" name="new_password" placeholder="Новый пароль" required></div>
    <div class="mb-3"><input class="form-control" type="password" name="confirm_password" placeholder="Подтвердите пароль" required></div>
    <button class="btn btn-warning" type="submit">Сменить пароль</button>
</form>
<a href="/dashboard" class="btn btn-secondary mt-3">Назад</a>
"""

@app.get("/profile")
def profile(request: Request):
    if not request.session.get("user_id"):
        return RedirectResponse("/login")
    content = html_profile.format(username=request.session["username"], message="")
    return HTMLResponse(content=render_page(content, request))

@app.post("/profile/change-password")
def change_password(request: Request, old_password: str = Form(...), new_password: str = Form(...), confirm_password: str = Form(...), db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login")
    if not verify_password(old_password, user.hashed_password):
        content = html_profile.format(username=user.username, message='<div class="alert alert-danger">Неверный старый пароль</div>')
        return HTMLResponse(content=render_page(content, request))
    if new_password != confirm_password:
        content = html_profile.format(username=user.username, message='<div class="alert alert-danger">Пароли не совпадают</div>')
        return HTMLResponse(content=render_page(content, request))
    if len(new_password) < 4:
        content = html_profile.format(username=user.username, message='<div class="alert alert-danger">Пароль слишком короткий (минимум 4 символа)</div>')
        return HTMLResponse(content=render_page(content, request))
    user.hashed_password = hash_password(new_password)
    db.commit()
    content = html_profile.format(username=user.username, message='<div class="alert alert-success">Пароль успешно изменён</div>')
    return HTMLResponse(content=render_page(content, request))

@app.get("/stats")
def statistics(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login")
    companies_count = db.query(models.Company).filter(models.Company.user_id == user.id).count()
    deals_count = db.query(models.Deal).filter(models.Deal.user_id == user.id).count()
    total_amount = db.query(func.sum(models.Deal.amount)).filter(models.Deal.user_id == user.id).scalar() or 0
    avg_amount = db.query(func.avg(models.Deal.amount)).filter(models.Deal.user_id == user.id).scalar() or 0
    status_stats = db.query(models.Deal.status, func.count(models.Deal.id)).filter(models.Deal.user_id == user.id).group_by(models.Deal.status).all()
    status_html = "<ul>"
    for status, count in status_stats:
        status_html += f"<li>{status}: {count}</li>"
    status_html += "</ul>"
    content = f"""
    <h2>Статистика</h2>
    <ul>
        <li>Компаний: {companies_count}</li>
        <li>Сделок: {deals_count}</li>
        <li>Общая сумма сделок: {total_amount} руб.</li>
        <li>Средняя сумма сделки: {avg_amount:.2f} руб.</li>
    </ul>
    <h3>Статусы сделок</h3>
    {status_html}
    <a href="/dashboard" class="btn btn-secondary">Назад</a>
    """
    return HTMLResponse(content=render_page(content, request))

@app.get("/dashboard")
def dashboard(request: Request, db: Session = Depends(get_db)):
    # 1. Проверка авторизации
    if not request.session.get("user_id"):
        return RedirectResponse("/login")

    # 2. Получение пользователя из БД
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login")

    per_page = 5
    page = int(request.query_params.get("page", 1))
    search = request.query_params.get("search", "")

    # 3. Правильные запросы к БД
    companies_query = db.query(models.Company).filter(models.Company.user_id == user.id)
    if search:
        companies_query = companies_query.filter(models.Company.name.contains(search))
    companies_total = companies_query.count()
    companies = companies_query.offset((page - 1) * per_page).limit(per_page).all()

    deals_query = db.query(models.Deal).filter(models.Deal.user_id == user.id)
    if search:
        deals_query = deals_query.filter(or_(models.Deal.name.contains(search), models.Deal.company.has(models.Company.name.contains(search))))
    deals_total = deals_query.count()
    deals = deals_query.offset((page - 1) * per_page).limit(per_page).all()

    total_pages = max(companies_total, deals_total) // per_page + (1 if max(companies_total, deals_total) % per_page else 0)
    pagination_html = ""
    if total_pages > 1:
        pagination_html = '<nav><ul class="pagination">'
        for p in range(1, total_pages + 1):
            active = "active" if p == page else ""
            pagination_html += f'<li class="page-item {active}"><a class="page-link" href="?page={p}&search={search}">{p}</a></li>'
        pagination_html += '</ul></nav>'

    comp_list = "<ul class='list-group mb-3'>"
    for c in companies:
        comp_list += f"""
        <li class='list-group-item d-flex justify-content-between align-items-center'>
            {c.name} (тел: {c.phone or '—'}, email: {c.email or '—'})
            <div>
                <a href="/companies/edit/{c.id}" class="btn btn-sm btn-warning me-2">Ред.</a>
                <a href="/companies/delete/{c.id}" class="btn btn-sm btn-danger" onclick="return confirm('Удалить компанию? Все её сделки также будут удалены.');">Удалить</a>
            </div>
        </li>
        """
    comp_list += "</ul>"

    deal_list = "<ul class='list-group mb-3'>"
    for d in deals:
        company_name = d.company.name if d.company else "—"
        deal_list += f"""
        <li class='list-group-item d-flex justify-content-between align-items-center'>
            {d.name} - {d.amount} руб. ({d.status}) [Компания: {company_name}]
            <div>
                <a href="/deals/edit/{d.id}" class="btn btn-sm btn-warning me-2">Ред.</a>
                <a href="/deals/delete/{d.id}" class="btn btn-sm btn-danger" onclick="return confirm('Удалить сделку?');">Удалить</a>
            </div>
        </li>
        """
    deal_list += "</ul>"

    content = f"""
    <h2>Дашборд</h2>
    <p>Добро пожаловать, {request.session['username']}!</p>
    <form method="get" class="search-form">
        <div class="input-group">
            <input type="text" class="form-control" name="search" placeholder="Поиск по названию компании/сделки" value="{search}">
            <button class="btn btn-outline-secondary" type="submit">Искать</button>
            <a href="/dashboard" class="btn btn-outline-danger">Сбросить</a>
        </div>
    </form>
    <h3>Компании</h3>
    {comp_list}
    <a href="/companies/create" class="btn btn-primary mb-3">Добавить компанию</a>
    <h3>Сделки</h3>
    {deal_list}
    <a href="/deals/create" class="btn btn-primary mb-3">Добавить сделку</a>
    <br>
    <a href="/export/deals" class="btn btn-secondary">Выгрузить сделки в CSV</a>
    {pagination_html}
    """
    return HTMLResponse(content=render_page(content, request))

html_company_form = """
<h2>{title}</h2>
{error}
<form method="post">
    <div class="mb-3"><input class="form-control" type="text" name="name" placeholder="Название" value="{name}" required></div>
    <div class="mb-3"><input class="form-control" type="text" name="phone" placeholder="Телефон" value="{phone}"></div>
    <div class="mb-3"><input class="form-control" type="email" name="email" placeholder="Email" value="{email}"></div>
    <button class="btn btn-success" type="submit">Сохранить</button>
    <a href="/dashboard" class="btn btn-secondary">Отмена</a>
</form>
"""

@app.get("/companies/create")
def create_company_form(request: Request):
    if not request.session.get("user_id"):
        return RedirectResponse("/login")
    return HTMLResponse(content=render_page(html_company_form.format(title="Новая компания", error="", name="", phone="", email=""), request))

@app.post("/companies/create")
def create_company(request: Request, name: str = Form(...), phone: str = Form(""), email: str = Form(""), db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login")
    company = models.Company(name=name, phone=phone, email=email, user_id=user.id)
    db.add(company)
    db.commit()
    return RedirectResponse("/dashboard", status_code=303)

@app.get("/companies/edit/{company_id}")
def edit_company_form(request: Request, company_id: int, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login")
    company = db.query(models.Company).filter(models.Company.id == company_id, models.Company.user_id == user.id).first()
    if not company:
        return RedirectResponse("/dashboard", status_code=303)
    form = html_company_form.format(
        title="Редактирование компании",
        error="",
        name=company.name,
        phone=company.phone or "",
        email=company.email or ""
    )
    return HTMLResponse(content=render_page(form, request))

@app.post("/companies/edit/{company_id}")
def edit_company(request: Request, company_id: int, name: str = Form(...), phone: str = Form(""), email: str = Form(""), db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login")
    company = db.query(models.Company).filter(models.Company.id == company_id, models.Company.user_id == user.id).first()
    if not company:
        return RedirectResponse("/dashboard", status_code=303)
    company.name = name
    company.phone = phone
    company.email = email
    db.commit()
    return RedirectResponse("/dashboard", status_code=303)

@app.get("/companies/delete/{company_id}")
def delete_company(request: Request, company_id: int, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login")
    company = db.query(models.Company).filter(models.Company.id == company_id, models.Company.user_id == user.id).first()
    if not company:
        return RedirectResponse("/dashboard", status_code=303)
    db.query(models.Deal).filter(models.Deal.company_id == company_id).delete()
    db.delete(company)
    db.commit()
    return RedirectResponse("/dashboard", status_code=303)

html_deal_form = """
<h2>{title}</h2>
{error}
<form method="post" enctype="multipart/form-data">
    <div class="mb-3"><input class="form-control" type="text" name="name" placeholder="Название сделки" value="{name}" required></div>
    <div class="mb-3"><input class="form-control" type="number" name="amount" placeholder="Сумма" value="{amount}" required></div>
    <div class="mb-3">
        <select class="form-select" name="status">
            <option value="new" {sel_new}>Новая</option>
            <option value="in_progress" {sel_progress}>В работе</option>
            <option value="won" {sel_won}>Выиграна</option>
            <option value="lost" {sel_lost}>Проиграна</option>
        </select>
    </div>
    <div class="mb-3">
        <select class="form-select" name="company_id" required>
            {company_options}
        </select>
    </div>
    <div class="mb-3"><input class="form-control" type="file" name="document"></div>
    <button class="btn btn-success" type="submit">Сохранить</button>
    <a href="/dashboard" class="btn btn-secondary">Отмена</a>
</form>
"""

def get_company_options(user_id: int, db: Session, selected_id: int = None):
    companies = db.query(models.Company).filter(models.Company.user_id == user_id).all()
    options = ""
    for c in companies:
        selected = "selected" if selected_id == c.id else ""
        options += f'<option value="{c.id}" {selected}>{c.name}</option>'
    return options

@app.get("/deals/create")
def create_deal_form(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login")
    companies = db.query(models.Company).filter(models.Company.user_id == user.id).all()
    if not companies:
        error = '<div class="alert alert-warning">Сначала создайте компанию!</div>'
        content = html_deal_form.format(title="Новая сделка", error=error, name="", amount="", company_options="", sel_new="selected", sel_progress="", sel_won="", sel_lost="")
        return HTMLResponse(content=render_page(content, request))
    options = get_company_options(user.id, db)
    content = html_deal_form.format(title="Новая сделка", error="", name="", amount="", company_options=options, sel_new="selected", sel_progress="", sel_won="", sel_lost="")
    return HTMLResponse(content=render_page(content, request))

@app.post("/deals/create")
async def create_deal(
    request: Request,
    name: str = Form(...),
    amount: int = Form(...),
    status: str = Form("new"),
    company_id: int = Form(...),
    document: UploadFile = File(None),
    db: Session = Depends(get_db)
):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login")
    company = db.query(models.Company).filter(models.Company.id == company_id, models.Company.user_id == user.id).first()
    if not company:
        return RedirectResponse("/dashboard", status_code=303)
    deal = models.Deal(name=name, amount=amount, status=status, company_id=company_id, user_id=user.id)
    db.add(deal)
    db.commit()
    db.refresh(deal)
    if document and document.filename:
        file_path = f"uploads/user_{user.id}_deal_{deal.id}_{document.filename}"
        with open(file_path, "wb") as f:
            f.write(await document.read())
    return RedirectResponse("/dashboard", status_code=303)

@app.get("/deals/edit/{deal_id}")
def edit_deal_form(request: Request, deal_id: int, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login")
    deal = db.query(models.Deal).filter(models.Deal.id == deal_id, models.Deal.user_id == user.id).first()
    if not deal:
        return RedirectResponse("/dashboard", status_code=303)
    sel_new = "selected" if deal.status == "new" else ""
    sel_progress = "selected" if deal.status == "in_progress" else ""
    sel_won = "selected" if deal.status == "won" else ""
    sel_lost = "selected" if deal.status == "lost" else ""
    options = get_company_options(user.id, db, selected_id=deal.company_id)
    content = html_deal_form.format(
        title="Редактирование сделки",
        error="",
        name=deal.name,
        amount=deal.amount,
        company_options=options,
        sel_new=sel_new,
        sel_progress=sel_progress,
        sel_won=sel_won,
        sel_lost=sel_lost
    )
    return HTMLResponse(content=render_page(content, request))

@app.post("/deals/edit/{deal_id}")
async def edit_deal(
    request: Request,
    deal_id: int,
    name: str = Form(...),
    amount: int = Form(...),
    status: str = Form("new"),
    company_id: int = Form(...),
    document: UploadFile = File(None),
    db: Session = Depends(get_db)
):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login")
    deal = db.query(models.Deal).filter(models.Deal.id == deal_id, models.Deal.user_id == user.id).first()
    if not deal:
        return RedirectResponse("/dashboard", status_code=303)
    deal.name = name
    deal.amount = amount
    deal.status = status
    deal.company_id = company_id
    db.commit()
    if document and document.filename:
        file_path = f"uploads/user_{user.id}_deal_{deal.id}_{document.filename}"
        with open(file_path, "wb") as f:
            f.write(await document.read())
    return RedirectResponse("/dashboard", status_code=303)

@app.get("/deals/delete/{deal_id}")
def delete_deal(request: Request, deal_id: int, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login")
    deal = db.query(models.Deal).filter(models.Deal.id == deal_id, models.Deal.user_id == user.id).first()
    if not deal:
        return RedirectResponse("/dashboard", status_code=303)
    db.delete(deal)
    db.commit()
    return RedirectResponse("/dashboard", status_code=303)

@app.get("/api/deals")
def api_get_deals(request: Request, db: Session = Depends(get_db), page: int = 1, limit: int = 10):
    user = get_current_user(request, db)
    if not user:
        raise HTTPException(status_code=401, detail="Unauthorized")
    query = db.query(models.Deal).filter(models.Deal.user_id == user.id)
    total = query.count()
    deals = query.offset((page - 1) * limit).limit(limit).all()
    return {
        "total": total,
        "page": page,
        "limit": limit,
        "data": [{"id": d.id, "name": d.name, "amount": d.amount, "status": d.status, "company_id": d.company_id} for d in deals]
    }

@app.post("/api/deals")
def api_create_deal(
    request: Request,
    name: str = Form(...),
    amount: int = Form(...),
    status: str = Form("new"),
    company_id: int = Form(...),
    db: Session = Depends(get_db)
):
    user = get_current_user(request, db)
    if not user:
        raise HTTPException(status_code=401, detail="Unauthorized")
    company = db.query(models.Company).filter(models.Company.id == company_id, models.Company.user_id == user.id).first()
    if not company:
        raise HTTPException(status_code=400, detail="Invalid company")
    deal = models.Deal(name=name, amount=amount, status=status, company_id=company_id, user_id=user.id)
    db.add(deal)
    db.commit()
    return {"id": deal.id, "name": deal.name}

@app.get("/export/deals")
def export_deals_csv(request: Request, db: Session = Depends(get_db), search: str = ""):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login")
    query = db.query(models.Deal).filter(models.Deal.user_id == user.id)
    if search:
        query = query.filter(or_(models.Deal.name.contains(search), models.Deal.company.has(models.Company.name.contains(search))))
    deals = query.all()
    output = io.StringIO()
    writer = csv.writer(output, delimiter=';')
    writer.writerow(["ID", "Название", "Сумма", "Статус", "Компания_ID"])
    for d in deals:
        writer.writerow([d.id, d.name, d.amount, d.status, d.company_id])
    content = output.getvalue().encode("utf-8-sig")
    response = Response(content, media_type="text/csv")
    response.headers["Content-Disposition"] = "attachment; filename=deals.csv"
    return response

@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login")