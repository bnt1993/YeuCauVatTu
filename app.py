"""Phần mềm đặt vật tư theo mã SAP, duyệt nhiều cấp. Chạy: python app.py"""
import base64
import io
import json
import logging
import mimetypes
import os
import re
import secrets
import socket
import threading
import time
import uuid
from datetime import date, datetime, timedelta
from functools import wraps

from flask import (Flask, abort, flash, g, jsonify, redirect, render_template, request, send_file,
                   send_from_directory, session, url_for)
from PIL import Image, ImageOps
from werkzeug.security import check_password_hash, generate_password_hash

import db
import excel
import flow
import jobs
import mailer
import report
import stock

PORT = int(os.environ.get("VATTU_PORT", "8080"))
PAGE = 50
MAX_ITEMS = 60
MAX_PHOTOS = 6          # ảnh cho mỗi dòng vật tư
EMAIL = re.compile(r"[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+")

# Registry của Windows đôi khi khai sai kiểu file, làm trình duyệt chặn script.
for ext, kind in ((".js", "text/javascript"), (".css", "text/css"), (".svg", "image/svg+xml"), (".woff2", "font/woff2")):
    mimetypes.add_type(kind, ext)

app = Flask(__name__)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  PERMANENT_SESSION_LIFETIME=timedelta(days=7),
                  MAX_CONTENT_LENGTH=200 * 1024 * 1024, MAX_FORM_PARTS=3000,
                  SEND_FILE_MAX_AGE_DEFAULT=3600)


# ---------- Khung chung ----------

def con():
    if "con" not in g:
        g.con = db.connect()
    return g.con


@app.teardown_appcontext
def _close(_):
    c = g.pop("con", None)
    if c:
        c.close()


# ---------- Nhật ký sử dụng và người đang online ----------

ONLINE_SECONDS = 150            # trang đang mở báo có mặt mỗi 60 giây
_online = {}                    # (id tài khoản, IP, thiết bị) -> lần cuối thấy
_online_lock = threading.Lock()


def device():
    """Tên ngắn của thiết bị, ví dụ 'Edge, Windows'."""
    ua = request.headers.get("User-Agent", "")
    browser = next((n for k, n in (("Edg", "Edge"), ("Chrome", "Chrome"), ("Firefox", "Firefox"), ("Safari", "Safari"))
                    if k in ua), "Khác")
    system = next((n for k, n in (("Windows", "Windows"), ("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"),
                                  ("Mac OS", "Mac"), ("Linux", "Linux")) if k in ua), "")
    return f"{browser}, {system}" if system else browser


def log(action, detail="", user=None):
    u = user or g.user
    con().execute("INSERT INTO activity(user_id,user_name,action,detail,ip,device,at) VALUES(?,?,?,?,?,?,?)",
                  (u["id"], u["full_name"], action, detail[:300], request.remote_addr or "", device(), db.now()))


def seen(user):
    """Ghi nhận có mặt; cơ sở dữ liệu chỉ ghi mỗi phút một lần cho nhẹ."""
    key, t = (user["id"], request.remote_addr or "", device()), time.time()
    with _online_lock:
        for k in [k for k, v in _online.items() if v < t - ONLINE_SECONDS]:
            del _online[k]
        _online[key] = t
    if user["last_seen"][:16] != db.now()[:16]:
        con().execute("UPDATE users SET last_seen=? WHERE id=?", (db.now(), user["id"]))


def gone(user_id, everywhere=False):
    with _online_lock:
        for k in list(_online):
            if k[0] == user_id and (everywhere or k[1:] == (request.remote_addr or "", device())):
                del _online[k]


def online():
    """{id tài khoản: ['IP, thiết bị', ...]} đang mở phần mềm."""
    out, t = {}, time.time()
    with _online_lock:
        for (uid, ip, dev), v in _online.items():
            if v >= t - ONLINE_SECONDS:
                out.setdefault(uid, []).append(f"{dev}, {ip}")
    return out


def wants_json():
    return request.headers.get("X-Requested-With") == "fetch"


@app.before_request
def gate():
    if request.endpoint in ("static", "alive"):
        return None
    session.setdefault("csrf", secrets.token_hex(16))
    g.user = None
    if session.get("uid"):
        u = con().execute("SELECT * FROM users WHERE id=? AND active=1", (session["uid"],)).fetchone()
        if u and u["session_ver"] == session.get("sv"):
            g.user = flow.with_hats(con(), u)
            seen(u)
    if request.method == "POST" and not secrets.compare_digest(
            session["csrf"].encode(), request.form.get("csrf", "").encode()):
        msg = "Phiên làm việc đã hết. Đăng nhập lại ở tab khác, tải lại trang rồi thử lại."
        if wants_json():
            return jsonify(errors=[msg]), 400
        return render_template("message.html", title="Chưa lưu được", text=msg), 400
    if request.endpoint in ("login", "setup"):
        return None
    if not con().execute("SELECT 1 FROM users LIMIT 1").fetchone():
        return redirect(url_for("setup"))
    if g.user is None:
        if wants_json():
            return jsonify(errors=["Bạn đã bị đăng xuất. Đăng nhập lại ở tab khác, tải lại trang rồi gửi lại."]), 401
        nxt = request.full_path if request.method == "GET" and request.path != "/" else None
        return redirect(url_for("login", next=nxt))
    if g.user["must_change"] and request.endpoint not in ("password", "logout"):
        return redirect(url_for("password"))
    return None


@app.get("/dang-chay")
def alive():
    """Để bản .exe nhận ra máy chủ của chính nó."""
    return "dat-vat-tu", {"Content-Type": "text/plain"}


@app.get("/co-mat")
def presence():
    """Trang đang mở gọi mỗi phút để quản trị thấy tài khoản đang online."""
    return "", 204


@app.after_request
def headers(r):
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["X-Frame-Options"] = "DENY"
    r.headers["Referrer-Policy"] = "same-origin"
    r.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
        "frame-ancestors 'none'; form-action 'self'; base-uri 'none'")
    return r


def admin_only(f):
    @wraps(f)
    def inner(*a, **k):
        if not g.user["is_admin"]:
            abort(403)
        return f(*a, **k)
    return inner


@app.context_processor
def common():
    out = dict(flow=flow, user=g.get("user"), csrf=session.get("csrf", ""), waiting=0, to_order=0, mail_warning="")
    u = g.get("user")
    if not u:
        return out
    sql, args = flow.mine_sql(u)
    out["waiting"] = con().execute(f"SELECT COUNT(*) FROM requests r WHERE {sql}", args).fetchone()[0]
    if u["role"] == "warehouse":
        sql, args = flow.scope_sql(dict(u, is_admin=0))
        out["to_order"] = con().execute(
            f"SELECT COUNT(*) FROM requests r WHERE r.status='done' AND {flow.TO_ORDER} AND {sql}", args).fetchone()[0]
    if u["is_admin"]:
        cfg = db.settings(con())
        bad = con().execute("SELECT COUNT(*) FROM mails WHERE status='failed'").fetchone()[0]
        if cfg.get("mail_mode", "off") == "off":
            out["mail_warning"] = "Chưa bật gửi mail nên các cấp duyệt chưa nhận được thông báo."
        elif bad:
            out["mail_warning"] = f"Có {bad} mail không gửi được."
    return out


app.add_template_filter(flow.fmt_date, "ngay")
app.add_template_filter(flow.fmt_qty, "sl")
app.add_template_filter(flow.qty_input, "sl_nhap")
app.add_template_filter(stock.number, "so")
app.add_template_filter(report.duration, "thoiluong")


@app.template_filter("gio")
def fmt_time(s):
    return f"{s[8:10]}/{s[5:7]}, {s[11:16]}" if s else ""


@app.template_filter("cho")
def waited(s):
    days = (datetime.now(db.VN).date() - date.fromisoformat(s[:10])).days
    return "Chờ từ hôm nay" if days <= 0 else f"Chờ {days} ngày"


@app.template_filter("phutrach")
def halls_text(u):
    return flow.halls_text(u["halls"], len(db.halls(con())))


@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(413)
@app.errorhandler(500)
def on_error(e):
    code = getattr(e, "code", 500)
    title, text = {
        403: ("Bạn không có quyền xem trang này", "Nếu cần quyền, báo quản trị phần mềm."),
        404: ("Không tìm thấy", "Phiếu hoặc trang này không tồn tại."),
        413: ("Ảnh quá nặng", "Bớt ảnh rồi gửi lại."),
    }.get(code, ("Phần mềm gặp lỗi", "Thử lại. Nếu vẫn lỗi, báo quản trị xem file data/vattu.log."))
    if wants_json():
        return jsonify(errors=[f"{title}. {text}"]), code
    return render_template("message.html", title=title, text=text), code


# ---------- Đăng nhập ----------

_fails = {}
_fails_lock = threading.Lock()
_DUMMY = generate_password_hash("x")


def too_many(key):
    with _fails_lock:
        recent = [t for t in _fails.get(key, []) if t > time.time() - 600]
        _fails[key] = recent
        return len(recent) >= 8


def sign_in(user):
    session.clear()
    session.permanent = True
    session.update(uid=user["id"], sv=user["session_ver"], csrf=secrets.token_hex(16))


def safe_next(url):
    return url if url and re.match(r"/(?![/\\])", url) and not re.search(r"[\x00-\x1f\\]", url) else url_for("home")


@app.route("/cai-dat-lan-dau", methods=["GET", "POST"])
def setup():
    if con().execute("SELECT 1 FROM users LIMIT 1").fetchone():
        return redirect(url_for("home"))
    if request.remote_addr not in ("127.0.0.1", "::1"):
        return render_template("message.html", title="Phần mềm chưa được cài đặt",
                               text="Tạo tài khoản quản trị trên chính máy đang chạy phần mềm này."), 403
    f, errors = request.form, []
    if request.method == "POST":
        name, username, pw = clean(f, "full_name", 80), clean(f, "username", 40), f.get("password", "")
        if not name or not re.fullmatch(r"[\w.\-@]{1,40}", username):
            errors.append("Điền họ tên và ID đăng nhập (chữ, số, dấu chấm, không có dấu cách).")
        errors += check_new_password(pw, f.get("password2", ""))
        if not errors:
            with db.write(con()):
                if con().execute("SELECT 1 FROM users LIMIT 1").fetchone():
                    abort(403)
                con().execute("INSERT INTO users(username,full_name,is_admin,pw_hash) VALUES(?,?,1,?)",
                              (username, name, generate_password_hash(pw)))
                db.set_setting(con(), "base_url", f"http://{server_name()}:{PORT}")
            first = con().execute("SELECT * FROM users LIMIT 1").fetchone()
            sign_in(first)
            log("Tạo tài khoản quản trị", user=first)
            flash("Đã tạo tài khoản quản trị. Tiếp theo: thêm tài khoản cho các cấp duyệt.")
            return redirect(url_for("users"))
    return render_template("setup.html", errors=errors, f=f)


@app.route("/dang-nhap", methods=["GET", "POST"])
def login():
    if not con().execute("SELECT 1 FROM users LIMIT 1").fetchone():
        return redirect(url_for("setup"))
    nxt = request.values.get("next", "")
    if g.user:
        return redirect(safe_next(nxt))
    error = ""
    if request.method == "POST":
        name = request.form.get("username", "").strip()
        key = (name.lower(), request.remote_addr)
        u = con().execute("SELECT * FROM users WHERE username=? AND active=1", (name,)).fetchone()
        if too_many(key):
            error = "Sai quá nhiều lần. Đợi 10 phút rồi thử lại, hoặc nhờ quản trị cấp mật khẩu mới."
        elif check_password_hash(u["pw_hash"] if u else _DUMMY, request.form.get("password", "")) and u:
            _fails.pop(key, None)
            sign_in(u)
            seen(u)
            log("Đăng nhập", user=u)
            return redirect(safe_next(nxt))
        else:
            with _fails_lock:
                _fails.setdefault(key, []).append(time.time())
            if u:
                log("Đăng nhập sai mật khẩu", user=u)
            error = "ID hoặc mật khẩu không đúng."
    return render_template("login.html", error=error, next=nxt, trial=os.environ.get("VATTU_TRIAL")), 401 if error else 200


@app.post("/dang-xuat")
def logout():
    log("Đăng xuất")
    gone(g.user["id"])
    session.clear()
    return redirect(url_for("login"))


def check_new_password(pw, again):
    if len(pw) < 8:
        return ["Mật khẩu cần ít nhất 8 ký tự."]
    if pw != again:
        return ["Hai lần nhập mật khẩu không giống nhau."]
    return []


@app.route("/doi-mat-khau", methods=["GET", "POST"])
def password():
    errors = []
    if request.method == "POST":
        pw = request.form.get("password", "")
        if not check_password_hash(g.user["pw_hash"], request.form.get("current", "")):
            errors.append("Mật khẩu hiện tại không đúng.")
        elif check_password_hash(g.user["pw_hash"], pw):
            errors.append("Mật khẩu mới phải khác mật khẩu hiện tại.")
        errors += check_new_password(pw, request.form.get("password2", ""))
        if not errors:
            con().execute("UPDATE users SET pw_hash=?, must_change=0, session_ver=session_ver+1 WHERE id=?",
                          (generate_password_hash(pw), g.user["id"]))
            sign_in(con().execute("SELECT * FROM users WHERE id=?", (g.user["id"],)).fetchone())
            log("Đổi mật khẩu của mình")
            flash("Đã đổi mật khẩu.")
            return redirect(url_for("home"))
    return render_template("password.html", errors=errors)


# ---------- Danh sách ----------

@app.get("/")
def home():
    if g.user["is_admin"] and not g.user["role"]:
        return redirect(url_for("listing", loc="dang-duyet"))
    return redirect(url_for("listing"))


def list_query(loc, q):
    where, args = flow.scope_sql(g.user)
    if loc == "cho-toi":
        where, args = flow.mine_sql(g.user)
    elif loc == "dang-duyet":
        where += " AND r.status='open'"
    elif loc == "dang-mua":
        where += f" AND r.status='done' AND {flow.NOT_FINISHED}"
    elif loc == "xong":
        where += f" AND r.status='done' AND NOT {flow.NOT_FINISHED}"
    if q:
        like = "%" + re.sub(r"([\\%_])", r"\\\1", q) + "%"
        where += (" AND (r.code LIKE ? ESCAPE '\\' OR r.purpose LIKE ? ESCAPE '\\' OR r.machine LIKE ? ESCAPE '\\' "
                  "OR EXISTS(SELECT 1 FROM items i WHERE i.request_id=r.id AND "
                  "(i.sap_code LIKE ? ESCAPE '\\' OR i.name LIKE ? ESCAPE '\\' OR i.part_no LIKE ? ESCAPE '\\' "
                  "OR i.supplier LIKE ? ESCAPE '\\')))")
        args = args + [like] * 7
    return where, args


TABS = [("cho-toi", "Chờ tôi"), ("dang-duyet", "Đang duyệt"), ("dang-mua", "Đang đặt hàng"), ("xong", "Đã giao đủ"),
        ("tat-ca", "Tất cả")]


@app.get("/phieu")
def listing():
    loc = request.args.get("loc") or ("cho-toi" if g.user["role"] in flow.APPROVER_ROLES else "dang-duyet")
    if loc not in dict(TABS):
        abort(404)
    q = request.args.get("q", "").strip()[:100]
    page = max(1, request.args.get("trang", 1, type=int))
    where, args = list_query(loc, q)
    total = con().execute(f"SELECT COUNT(*) FROM requests r WHERE {where}", args).fetchone()[0]
    order = "r.urgent DESC, r.stage_since" if loc == "cho-toi" else "r.id DESC"
    rows = con().execute(
        f"""SELECT r.*, u.full_name AS requester_name,
            (SELECT COUNT(*) FROM items WHERE request_id=r.id) AS n_items,
            (SELECT group_concat(sap_code, ', ') FROM (SELECT sap_code FROM items WHERE request_id=r.id ORDER BY pos LIMIT 4)) AS codes,
            (SELECT group_concat(state,'|') FROM items WHERE request_id=r.id) AS states,
            (SELECT action FROM events WHERE request_id=r.id ORDER BY id DESC LIMIT 1) AS last_action,
            (SELECT comment FROM events WHERE request_id=r.id ORDER BY id DESC LIMIT 1) AS last_comment,
            (SELECT from_stage FROM events WHERE request_id=r.id ORDER BY id DESC LIMIT 1) AS last_from
            FROM requests r JOIN users u ON u.id=r.requester_id
            WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?""", args + [PAGE, (page - 1) * PAGE]).fetchall()
    return render_template("list.html", rows=rows, loc=loc, q=q, page=page, total=total, tabs=TABS,
                           pages=(total + PAGE - 1) // PAGE)


@app.get("/phieu/xuat-excel")
def export():
    from openpyxl import Workbook
    from openpyxl.styles import Font
    loc = request.args.get("loc", "tat-ca")
    if loc not in dict(TABS):
        abort(404)
    where, args = list_query(loc, request.args.get("q", "").strip()[:100])
    wb = Workbook()
    ws = wb.active
    ws.title = "Vật tư"
    ws.append(["Số phiếu"] + list(flow.LABELS.values()) + ["Hall", "Gấp", "Người yêu cầu", "Ngày tạo", "Trạng thái",
                                                          "Đặt hàng", "PR/PO", "Dự kiến về"])
    for c in ws[1]:
        c.font = Font(bold=True)

    def value(key, v):
        if key in ("qty", "reorder", "min_lot"):
            return float(v) if v else None
        return date.fromisoformat(v) if key in ("day", "eta") and v else v

    for r in con().execute(
            f"""SELECT r.code, r.hall, r.urgent, r.created_at, r.status, r.stage, u.full_name AS requester_name,
                i.state, i.po, i.eta, {','.join('i.' + k for k in flow.LABELS)}
                FROM requests r JOIN items i ON i.request_id=r.id JOIN users u ON u.id=r.requester_id
                WHERE {where} ORDER BY r.id, i.pos""", args):
        state = {"done": "Đã duyệt xong", "cancelled": "Đã hủy"}.get(r["status"], f"Chờ {flow.label(r['stage'])}")
        ws.append([r["code"]] + [value(k, r[k]) for k in flow.LABELS]
                  + [r["hall"], "Gấp" if r["urgent"] else "", r["requester_name"], date.fromisoformat(r["created_at"][:10]),
                     state, flow.TRACK[r["state"]] if r["status"] == "done" else "", r["po"], value("eta", r["eta"])])
        for c in ws[ws.max_row]:
            if isinstance(c.value, str):
                c.data_type = "s"           # chữ người dùng gõ không bao giờ thành công thức
            elif isinstance(c.value, date):
                c.number_format = "DD/MM/YYYY"
    for i, w in enumerate([15, 12, 12, 16, 36, 16, 18, 18, 11, 14, 13, 8, 30, 10, 7, 22, 12, 26, 16, 18, 13], 1):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    log("Tải danh sách phiếu về Excel", dict(TABS)[loc])
    return send_file(buf, as_attachment=True, download_name=f"dat-vat-tu-{db.now()[:10]}.xlsx")


# ---------- Tạo và sửa phiếu ----------

def clean(form, key, limit):
    return " ".join(form.get(key, "").split())[:limit]


def parse_qty(raw):
    """Trả về (số dạng chữ, lỗi). Không đoán khi '1.000' có thể là một hoặc một nghìn."""
    s = raw.replace(" ", "")
    if re.fullmatch(r"[1-9]\d{0,2}([.,]\d{3})+", s):
        return None, f"số lượng “{raw}” dễ hiểu nhầm. Ghi liền {re.sub('[.,]', '', s)} nếu là hàng nghìn, " \
                     "hoặc bỏ bớt số lẻ nếu là số thập phân"
    if not re.fullmatch(r"\d{1,9}([.,]\d{1,4})?", s) or not float(s.replace(",", ".")):
        return None, "số lượng phải là số lớn hơn 0" if raw else "thiếu số lượng"
    s = s.replace(",", ".")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s.lstrip("0") if s.lstrip("0")[:1] not in ("", ".") else "0" + s.lstrip("0"), None


def save_photo(file):
    """Kiểm tra đúng là ảnh, xoay cho đúng chiều, thu nhỏ, bỏ thông tin vị trí rồi lưu JPEG."""
    try:
        with Image.open(file.stream, formats=("JPEG", "PNG", "WEBP")) as im:
            if im.width * im.height > 60_000_000:
                raise ValueError
            im = ImageOps.exif_transpose(im)
            im.thumbnail((1600, 1600))
            if im.mode == "CMYK":
                im = im.convert("RGB")
            if im.mode != "RGB":
                rgba = im.convert("RGBA")
                im = Image.new("RGB", rgba.size, "white")
                im.paste(rgba, mask=rgba.getchannel("A"))
            name = f"{uuid.uuid4().hex}.jpg"
            im.save(db.PHOTOS / name, "JPEG", quality=82)
            return name
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


def drop_photos(names):
    for n in names:
        (db.PHOTOS / n).unlink(missing_ok=True)


def places():
    """Các khu vực người này được đặt vật tư: {'Hall 1|KS': ('Hall 1', 'KS')}."""
    return {f"{h}|{a}": (h, a) for h, areas in db.halls(con()).items() if flow.covers(g.user, h) for a in areas}


def new_password_hash(pw):
    """Mật khẩu tạm là chuỗi ngẫu nhiên dài nên băm nhanh vẫn an toàn; tạo hàng trăm tài khoản không phải chờ."""
    return generate_password_hash(pw, method="pbkdf2:sha256:2000")


def parse_plan(raw):
    """Reorder point, Min lot size: để trống được, 0 cũng được."""
    if raw in ("", "0"):
        return raw, None
    return parse_qty(raw)


def read_form(old=None, old_items=()):
    """Đọc và kiểm tra phiếu. Trả về (thông tin chung, các dòng, lỗi). g.unknown: các dòng có mã ngoài danh mục."""
    f, errors, items = request.form, [], []
    g.unknown, catalog, where, seen = [], stock.has_catalog(con()), places(), {}
    old_codes, units = {i["sap_code"] for i in old_items}, set(db.units(con()))
    old_units = {i["unit"].upper() for i in old_items}
    for n, key in enumerate(f.getlist("row")[:MAX_ITEMS + 1], 1):
        if not re.fullmatch(r"\d{1,6}", key):
            abort(400)
        hall, area = where.get(f.get(f"place_{key}", ""), ("", ""))
        x = {"day": f.get(f"day_{key}", ""), "hall": hall, "area": area,
             "sap_code": stock.clean_code(f.get(f"sap_{key}", "")), "name": clean(f, f"name_{key}", 200),
             "part_no": clean(f, f"part_{key}", 60), "supplier": clean(f, f"supplier_{key}", 80),
             "order_type": clean(f, f"otype_{key}", 20), "unit": clean(f, f"unit_{key}", 20).upper(),
             "note": clean(f, f"note_{key}", 200), "new_photos": [],
             "keep": [int(v) for v in f.getlist(f"keep_{key}") if v.isascii() and v.isdigit()],
             "files": [p for p in request.files.getlist(f"photo_{key}") if p.filename]}
        raw = {k: f.get(f"{k}_{key}", "").strip() for k in ("qty", "rop", "mls")}
        if not (x["sap_code"] or x["name"] or raw["qty"] or x["note"] or x["part_no"] or x["files"] or x["keep"]):
            continue                        # dòng trống
        bad = []
        try:
            date.fromisoformat(x["day"])
        except ValueError:
            bad.append("chọn Date")
        if not hall:
            bad.append("chọn Area")
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9._/\-]{0,39}", x["sap_code"]):
            bad.append("mã SAP chỉ gồm chữ không dấu, số và . _ - /" if x["sap_code"] else "thiếu mã SAP")
        elif (x["sap_code"], hall, area) in seen:
            bad.append(f"mã {x['sap_code']} đã có ở dòng {seen[x['sap_code'], hall, area]}, gộp số lượng vào một dòng")
        elif catalog and x["sap_code"] not in old_codes and not f.get(f"new_{key}") and not stock.known(con(), x["sap_code"]):
            g.unknown.append(key)
            bad.append(f"mã {x['sap_code']} không có trong danh mục, kiểm tra lại hoặc tick “Vẫn đặt mã này”")
        seen.setdefault((x["sap_code"], hall, area), n)
        if not x["name"]:
            bad.append("thiếu Description")
        for field, k, label, read in (("qty", "qty", "Qty need to order", parse_qty), ("reorder", "rop", "Reorder point", parse_plan),
                                      ("min_lot", "mls", "Min lot size", parse_plan)):
            x[field], err = read(raw[k])
            if err:
                bad.append(f"{label}: {err}")
        m = stock.get(con(), x["sap_code"])
        if not x["unit"]:
            bad.append("chọn Unit")
        elif x["unit"] not in units | old_units and not (m and m["unit"].upper() == x["unit"]):
            bad.append(f"Unit “{x['unit']}” không có trong danh sách ({', '.join(db.units(con()))})")
        if len(x["files"]) + len(x["keep"]) > MAX_PHOTOS:
            bad.append(f"tối đa {MAX_PHOTOS} ảnh")
        if bad:
            errors.append(f"Dòng {n}: {'; '.join(bad)}.")
        items.append(x)
    if not items:
        errors.append("Thêm ít nhất một vật tư.")
    if len(items) > MAX_ITEMS:
        errors.append(f"Mỗi phiếu tối đa {MAX_ITEMS} dòng. Tách thành nhiều phiếu.")
    halls = {x["hall"] for x in items if x["hall"]}
    if len(halls) > 1:                      # mỗi hall có Sup và Head riêng
        errors.append(f"Một phiếu chỉ dùng cho một hall. Tách riêng phiếu cho {', '.join(sorted(halls))}.")
    if not errors:                          # chỉ lưu ảnh khi mọi thứ khác đã đúng
        for n, x in enumerate(items, 1):
            for p in x["files"]:
                name = save_photo(p)
                if name:
                    x["new_photos"].append(name)
                else:
                    errors.append(f"Dòng {n}: không đọc được ảnh “{p.filename[:60]}”. Dùng ảnh JPG, PNG hoặc WebP.")
        if errors:
            drop_photos([n for x in items for n in x["new_photos"]])
    head = {"hall": "".join(halls) if len(halls) == 1 else "", "area": ", ".join(dict.fromkeys(x["area"] for x in items)),
            "purpose": flow.title(items) if items else "", "urgent": 1 if f.get("urgent") else 0,
            "needed_by": old["needed_by"] if old else "", "machine": old["machine"] if old else ""}
    return head, items, errors


def told(people):
    """Câu báo sau khi chuyển phiếu, nói đúng tình trạng gửi mail."""
    if not people:
        return "Người nhận tiếp theo chưa có địa chỉ mail nên không gửi được thông báo."
    names = ", ".join(people)
    if db.settings(con()).get("mail_mode", "off") == "off":
        return f"Chưa gửi được mail cho {names} vì quản trị chưa bật gửi mail."
    return f"Đang gửi mail cho {names}."


@app.route("/phieu/moi", methods=["GET", "POST"])
def new():
    if g.user["role"] not in flow.CREATORS:
        abort(403)
    if request.method == "POST":
        key = request.form.get("submit_key", "")
        if not re.fullmatch(r"[0-9a-f]{32}", key):
            abort(400)
        head, items, errors = read_form()
        if errors:
            return jsonify(errors=errors, unknown=g.unknown), 422
        files = [n for x in items for n in x["new_photos"]]
        try:
            req_id, people = flow.create(con(), g.user, head, items, key)
        except flow.FlowError as e:
            drop_photos(files)
            return jsonify(errors=[str(e)]), 409
        except Exception:
            drop_photos(files)
            raise
        if people is None:                  # đã tạo ở lần bấm trước
            drop_photos(files)
        else:
            mailer.wake.set()
            log("Gửi phiếu", f"{flow.get(con(), req_id)['code']}: {head['purpose']}")
            flash("Đã gửi phiếu. " + told(people))
        return jsonify(url=url_for("detail", req_id=req_id))
    return render_template("form.html", req=None, items=[], key=uuid.uuid4().hex, **form_lists())


@app.route("/phieu/<int:req_id>/sua", methods=["GET", "POST"])
def edit(req_id):
    req = flow.get(con(), req_id)
    if not req:
        abort(404)
    if not flow.can_edit(g.user, req):
        abort(403)
    if request.method == "POST":
        head, items, errors = read_form(req, flow.get_items(con(), req_id))
        if errors:
            return jsonify(errors=errors, unknown=g.unknown), 422
        files = [n for x in items for n in x["new_photos"]]
        try:
            people, unused = flow.resubmit(con(), g.user, req_id, request.form.get("version", 0, type=int), head, items)
        except flow.FlowError as e:
            drop_photos(files)
            return jsonify(errors=[str(e)]), 409
        except Exception:
            drop_photos(files)
            raise
        drop_photos(unused)
        mailer.wake.set()
        log("Sửa và gửi lại phiếu", req["code"])
        flash("Đã gửi lại phiếu. " + told(people))
        return jsonify(url=url_for("detail", req_id=req_id))
    return render_template("form.html", req=req, items=flow.get_items(con(), req_id), key="", **form_lists(),
                           reason=con().execute("SELECT * FROM events WHERE request_id=? AND action='return' "
                                                "ORDER BY id DESC", (req_id,)).fetchone())


def form_lists():
    """Danh sách khu vực và các gợi ý cho trang lập phiếu."""
    def used(col):
        return [r[0] for r in con().execute(
            f"SELECT {col} FROM items WHERE {col}<>'' GROUP BY {col} ORDER BY COUNT(*) DESC LIMIT 200")]
    types = [r[0] for r in con().execute("SELECT DISTINCT order_type FROM materials WHERE order_type<>'' LIMIT 50")]
    return dict(places=places(), first=first_approvers(), units=db.units(con()), many=len(db.halls_in_use(con())) > 1, today=db.now()[:10],
                suppliers=used("supplier"), types=list(dict.fromkeys(types + used("order_type"))))


def first_approvers():
    s = flow.first_stage(g.user)
    return {h: flow.names(flow.receivers(con(), s, h)) for h in db.halls_in_use(con())}


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@app.get("/phieu/mau-excel")
def request_template():
    areas = list(dict.fromkeys(a for _, a in places().values()))
    return send_file(excel.request_template(areas, db.units(con())), mimetype=XLSX, as_attachment=True,
                     download_name="Mau-phieu-dat-vat-tu.xlsx", max_age=0)


@app.post("/phieu/doc-excel")
def read_excel():
    """Đọc file mẫu và trả nội dung về để điền vào phiếu; chưa lưu gì."""
    if g.user["role"] not in flow.CREATORS:
        abort(403)
    file = request.files.get("file")
    if not file:
        return jsonify(errors=["Chọn file Excel."]), 422
    try:
        items = excel.read_request(file)
    except excel.ExcelError as e:
        return jsonify(errors=[str(e)]), 422
    if len(items) > MAX_ITEMS:
        return jsonify(errors=[f"File có {len(items)} dòng, mỗi phiếu tối đa {MAX_ITEMS} dòng. Tách thành nhiều file."]), 422
    notes, where = [], places()
    for x in items:
        found = [k for k, (h, a) in where.items() if excel.norm(a) == excel.norm(x["area"])]
        x["place"] = found[0] if len(found) == 1 else ""
        if x["area"] and not x["place"]:
            notes.append(f"Dòng {x['line']}: Area “{x['area']}” " + ("có ở nhiều hall" if found else "không có trong danh sách")
                         + ", chọn lại.")
    return jsonify(items=items, notes=notes[:10])


@app.get("/api/vat-tu")
def material():
    """Thông tin một mã: tên, đơn vị, tồn kho, phiếu khác đang đặt cùng mã."""
    code = stock.clean_code(request.args.get("ma", ""))
    m = stock.get(con(), code)
    r = m or con().execute("SELECT name, unit FROM items WHERE sap_code=? ORDER BY id DESC LIMIT 1", (code,)).fetchone()
    out = dict(name=r["name"], unit=r["unit"]) if r else {}
    # Số liệu đặt hàng: ưu tiên danh mục, thiếu thì lấy từ phiếu gần nhất của mã này.
    for field, col in (("part", "part_no"), ("supplier", "supplier"), ("otype", "order_type"), ("rop", "reorder"),
                       ("mls", "min_lot")):
        value = m[col] if m and col in m.keys() else ""
        if not value:
            last = con().execute(f"SELECT {col} FROM items WHERE sap_code=? AND {col}<>'' ORDER BY id DESC LIMIT 1",
                                 (code,)).fetchone()
            value = last[0] if last else ""
        out[field] = flow.qty_input(value) if field in ("rop", "mls") and value else value
    out["unknown"] = bool(code) and m is None and stock.has_catalog(con())
    if m and m["stock"] is not None:
        out["stock"] = f"Tồn {stock.number(m['stock'])} {m['unit']}" + (f" tại {m['bins']}" if m["bins"] else "")
    out["dup"] = [stock.dup_text(d) for d in stock.duplicates(con(), code, request.args.get("tru", 0, type=int))]
    return jsonify(out)


@app.get("/api/tim-vat-tu")
def material_search():
    q = request.args.get("q", "").strip()[:60]
    if len(q) < 2:
        return jsonify([])
    return jsonify([dict(code=m["code"], name=m["name"], unit=m["unit"],
                         stock="" if m["stock"] is None else f"Tồn {stock.number(m['stock'])} {m['unit']}")
                    for m in stock.search(con(), q)])


# ---------- Xem và duyệt ----------

@app.get("/phieu/<int:req_id>")
def detail(req_id):
    req = flow.get(con(), req_id)
    if not req:
        abort(404)
    if not flow.can_view(g.user, req):
        abort(403)
    events = con().execute("SELECT * FROM events WHERE request_id=? ORDER BY id", (req_id,)).fetchall()
    chain = []
    last = next(e for e in reversed(events) if e["action"] != "track")
    for s in range(flow.LAST + 1):
        done = next((e for e in reversed(events) if e["from_stage"] == s and e["action"] in ("submit", "approve")), None)
        cell = {"label": flow.label(s), "state": "todo", "name": "", "at": ""}
        if s and s < req["first_stage"] <= req["stage"]:
            cell.update(state="skip", name=req["requester_name"])
        elif s < req["stage"] or req["status"] == "done":
            cell.update(state="sent" if s == 0 else "ok", at=done["at"],
                        name=done["user_name"] + (f" (thay {done['for_name']})" if done["for_name"] else ""))
        elif s == req["stage"] and req["status"] == "open":
            names = req["requester_name"] if s == 0 else flow.names(flow.receivers(con(), s, req["hall"]))
            cell.update(state="now", name=names, at=req["stage_since"])
        elif s and s < req["first_stage"]:
            cell.update(state="skip")
        elif last["action"] == "return" and last["from_stage"] == s:
            cell.update(state="back", name=last["user_name"], at=last["at"])
        elif s > 0:
            cell["name"] = flow.names(flow.receivers(con(), s, req["hall"]))
        chain.append(cell)
    items = flow.get_items(con(), req_id)
    catalog = stock.has_catalog(con())
    for i in items:
        i["stock"] = stock.get(con(), i["sap_code"])
        i["dup"] = [dict(d, text=stock.dup_text(d), link=flow.can_view(g.user, d))
                    for d in stock.duplicates(con(), i["sap_code"], req_id)] if req["status"] == "open" else []
        i["unknown"] = catalog and i["stock"] is None
        i["is_new"] = not catalog and not con().execute("SELECT 1 FROM items WHERE sap_code=? AND request_id<?",
                                        (i["sap_code"], req_id)).fetchone()
    mails = con().execute("SELECT * FROM mails WHERE request_id=? ORDER BY id DESC", (req_id,)).fetchall()
    return render_template("detail.html", req=req, items=items, chain=chain, events=events[::-1], mails=mails,
                           can_act=flow.can_act(g.user, req), can_edit=flow.can_edit(g.user, req),
                           can_cancel=flow.can_cancel(g.user, req), last=last,
                           can_track=flow.can_track(g.user, req), track=flow.track_label([i["state"] for i in items]))


@app.get("/anh/<int:photo_id>")
def photo(photo_id):
    p = con().execute("SELECT * FROM photos WHERE id=?", (photo_id,)).fetchone()
    if not p:
        abort(404)
    if not flow.can_view(g.user, flow.get(con(), p["request_id"])):
        abort(403)
    r = send_from_directory(db.PHOTOS, p["filename"], mimetype="image/jpeg")
    r.headers["Cache-Control"] = "private, max-age=86400"
    return r


@app.post("/phieu/<int:req_id>/xu-ly")
def act(req_id):
    req = flow.get(con(), req_id)
    if not req:
        abort(404)
    if not flow.can_view(g.user, req):
        abort(403)
    f = request.form
    version, comment, action = f.get("version", 0, type=int), clean(f, "comment", 500), f.get("action")
    try:
        if action == "approve":
            people = flow.approve(con(), g.user, req_id, version, comment)
            flash(("Đã duyệt xong toàn bộ. " if req["stage"] == flow.LAST else "Đã duyệt. ") + told(people))
        elif action == "return":
            people = flow.send_back(con(), g.user, req_id, version, comment)
            flash(f"Đã trả về {flow.label(flow.back_stage(req))}. " + told(people))
        elif action == "track":
            eta = f.get("eta", "")
            if eta and not re.fullmatch(r"\d{4}-\d\d-\d\d", eta):
                abort(400)
            people = flow.track(con(), g.user, req_id, version, [int(x) for x in f.getlist("item") if x.isascii() and x.isdigit()],
                                f.get("state", ""), clean(f, "po", 40), eta, comment)
            flash("Đã cập nhật đặt hàng. " + (told(people) if people else ""))
        elif action == "cancel":
            flow.cancel(con(), g.user, req_id, version, comment)
            flash("Đã hủy phiếu.")
        else:
            abort(400)
        log({"approve": "Duyệt phiếu", "return": "Trả phiếu về", "track": "Cập nhật đặt hàng", "cancel": "Hủy phiếu"}[action],
            f"{req['code']} ({flow.label(req['stage'])})" + (f": {comment}" if comment else ""))
        mailer.wake.set()
    except flow.FlowError as e:
        flash(str(e), "error")
    return redirect(url_for("detail", req_id=req_id))


# ---------- Quản trị ----------

@app.get("/quan-tri/tai-khoan")
@admin_only
def users():
    rows = con().execute("SELECT * FROM users WHERE deleted='' ORDER BY active DESC, role='' DESC, role, full_name").fetchall()
    missing = []
    for h in db.halls_in_use(con()):
        for s in range(1, flow.LAST + 1):
            if not flow.approvers(con(), s, h):
                missing.append(f"{flow.label(s)} ({h})")
    no_mail = [u["full_name"] for u in rows if u["active"] and u["role"] in flow.APPROVER_ROLES and not u["email"]]
    return render_template("users.html", rows=rows, online=online(), missing=missing, no_mail=no_mail)


@app.get("/quan-tri/online")
@admin_only
def online_now():
    """Trang Tài khoản tự làm mới cột Hoạt động từ đây."""
    now = online()
    return jsonify({r["id"]: dict(on=now.get(r["id"], []), last=fmt_time(r["last_seen"]))
                    for r in con().execute("SELECT id, last_seen FROM users WHERE deleted=''")})


def temp_password():
    abc = "abcdefghjkmnpqrstuvwxyz23456789"
    return "-".join("".join(secrets.choice(abc) for _ in range(4)) for _ in range(3))


@app.route("/quan-tri/tai-khoan/moi", methods=["GET", "POST"])
@app.route("/quan-tri/tai-khoan/<int:uid>", methods=["GET", "POST"])
@admin_only
def user_form(uid=None):
    old = con().execute("SELECT * FROM users WHERE id=? AND deleted=''", (uid,)).fetchone() if uid else None
    if uid and not old:
        abort(404)
    errors, halls = [], list(db.halls(con()))
    u = dict(old) if old else dict(username="", full_name="", title="", level="", email="", role="requester",
                                    halls="", is_admin=0, active=1)
    if request.method == "POST":
        f = request.form
        u.update(username=f.get("username", "").strip(), full_name=clean(f, "full_name", 80),
                 title=clean(f, "title", 80), level=clean(f, "level", 20), email=f.get("email", "").strip(), role=f.get("role", ""),
                 is_admin=1 if f.get("is_admin") else 0, active=1 if (f.get("active") or not old) else 0)
        picked = [h for h in halls if h in f.getlist("halls")]
        everywhere = "*" in f.getlist("halls") or len(picked) == len(halls)
        u["halls"] = "" if everywhere or not picked else "|" + "|".join(picked) + "|"
        if not u["full_name"] or not re.fullmatch(r"[\w.\-@]{1,40}", u["username"]):
            errors.append("Điền họ tên và ID đăng nhập (chữ, số, dấu chấm, không có dấu cách).")
        if u["role"] and u["role"] not in flow.ROLES:
            abort(400)
        if not u["role"] and not u["is_admin"]:
            errors.append("Chọn vai trò trong quy trình.")
        if u["role"] and not picked and not everywhere:
            errors.append("Chọn hall mà người này phụ trách.")
        if u["level"] and u["level"] not in db.levels(con()) and not (old and old["level"] == u["level"]):
            errors.append("Chọn level trong danh sách.")
        if u["email"] and not EMAIL.fullmatch(u["email"]):
            errors.append("Địa chỉ mail chưa đúng.")
        if u["role"] in flow.APPROVER_ROLES and not u["email"]:
            errors.append("Người duyệt cần có mail để nhận thông báo.")
        if old and old["id"] == g.user["id"] and not (u["is_admin"] and u["active"]):
            errors.append("Không thể tự khóa hoặc tự bỏ quyền quản trị của mình.")
        if con().execute("SELECT 1 FROM users WHERE username=? AND id<>?", (u["username"], uid or 0)).fetchone():
            errors.append("ID này đã có người dùng.")
        if not errors:
            cols = ("username", "full_name", "title", "level", "email", "role", "halls", "is_admin", "active")
            try:
                with db.write(con()):
                    before = set(flow.stuck(con()))
                    if old:
                        con().execute(f"UPDATE users SET {','.join(c + '=?' for c in cols)}, "
                                      "session_ver=session_ver+? WHERE id=?",
                                      [u[c] for c in cols] + [0 if u["active"] else 1, uid])
                        left = sorted(set(flow.stuck(con())) - before)
                        if left:
                            raise flow.FlowError(f"Phiếu {', '.join(left[:5])} đang chờ người này duyệt và không còn ai "
                                                 "thay. Thêm người duyệt khác trước rồi hãy đổi.")
                    else:
                        pw = temp_password()
                        con().execute(f"INSERT INTO users({','.join(cols)},pw_hash,must_change) "
                                      f"VALUES({'?,' * len(cols)}?,1)", [u[c] for c in cols] + [new_password_hash(pw)])
            except flow.FlowError as e:
                errors.append(str(e))
            else:
                if old:
                    names = dict(username="ID", full_name="họ tên", title="chức vụ", level="level", email="mail", role="vai trò",
                                 halls="hall", is_admin="quyền quản trị", active="quyền đăng nhập")
                    diff = [names[c] for c in cols if u[c] != old[c]]
                    if not u["active"]:
                        gone(uid, True)
                    log("Sửa tài khoản", f"{u['full_name']} ({u['username']}): " + (", ".join(diff) or "không đổi gì"))
                    flash("Đã lưu tài khoản.")
                    return redirect(url_for("users"))
                log("Tạo tài khoản", f"{u['full_name']} ({u['username']})")
                return render_template("temp_password.html", name=u["full_name"], username=u["username"], pw=pw)
    return render_template("user_form.html", u=u, old=old, errors=errors, halls=halls, levels=db.levels(con()),
                           picked=flow.hall_list(u), everywhere=not u["halls"] and bool(old or request.method == "POST" and not any("Chọn hall" in e for e in errors))), 422 if errors else 200


@app.post("/quan-tri/tai-khoan/<int:uid>/mat-khau")
@admin_only
def reset_password(uid):
    u = other_account(uid)
    pw = temp_password()
    con().execute("UPDATE users SET pw_hash=?, must_change=1, session_ver=session_ver+1 WHERE id=?",
                  (new_password_hash(pw), uid))
    gone(uid, True)
    log("Đặt lại mật khẩu", f"{u['full_name']} ({u['username']})")
    return render_template("temp_password.html", name=u["full_name"], username=u["username"], pw=pw)


def other_account(uid):
    """Tài khoản khác tài khoản đang dùng, để quản trị không tự khóa mình."""
    u = con().execute("SELECT * FROM users WHERE id=? AND deleted=''", (uid,)).fetchone()
    if not u or uid == g.user["id"]:
        abort(404)
    return u


@app.post("/quan-tri/tai-khoan/<int:uid>/dang-xuat")
@admin_only
def sign_out_everywhere(uid):
    u = other_account(uid)
    con().execute("UPDATE users SET session_ver=session_ver+1 WHERE id=?", (uid,))
    gone(uid, True)
    log("Đăng xuất tài khoản khỏi mọi máy", f"{u['full_name']} ({u['username']})")
    flash(f"Đã đăng xuất {u['full_name']} khỏi mọi máy.")
    return redirect(url_for("user_form", uid=uid))


@app.post("/quan-tri/tai-khoan/<int:uid>/xoa")
@admin_only
def delete_user(uid):
    u = other_account(uid)
    try:
        with db.write(con()):
            before = set(flow.stuck(con()))
            con().execute("UPDATE delegations SET cancelled=1 WHERE from_id=? OR to_id=?", (uid, uid))
            used = any(con().execute(f"SELECT 1 FROM {t} WHERE {w} LIMIT 1", (uid,) * w.count("?")).fetchone()
                       for t, w in (("requests", "requester_id=?"), ("events", "user_id=?"), ("delegations", "from_id=? OR to_id=?")))
            if used:                        # còn tên trên phiếu cũ: ẩn tài khoản, trả lại ID để cấp cho người khác
                con().execute("UPDATE users SET active=0, deleted=?, username=?, email='', role='', is_admin=0, pw_hash='!', "
                              "session_ver=session_ver+1 WHERE id=?", (db.now(), f"{u['username']} đã xóa {uid}", uid))
            else:
                con().execute("DELETE FROM users WHERE id=?", (uid,))
            left = sorted(set(flow.stuck(con())) - before)
            if left:
                raise flow.FlowError(f"Chưa xóa được: phiếu {', '.join(left[:5])} đang chờ người này duyệt và không còn ai thay. "
                                     "Thêm người duyệt khác trước.")
    except flow.FlowError as e:
        flash(str(e), "error")
        return redirect(url_for("user_form", uid=uid))
    gone(uid, True)
    log("Xóa tài khoản", f"{u['full_name']} ({u['username']})")
    flash(f"Đã xóa tài khoản {u['full_name']}. Các phiếu cũ vẫn giữ tên người này.")
    return redirect(url_for("users"))


@app.get("/quan-tri/nhat-ky")
@admin_only
def activity():
    who, page = request.args.get("nguoi", 0, type=int), max(1, request.args.get("trang", 1, type=int))
    where, args, days = "1=1", [], {}
    if who:
        where, args = "user_id=?", [who]
    for k, op, tail in (("tu", ">=", ""), ("den", "<=", " 23:59:59")):
        try:
            days[k] = date.fromisoformat(request.args.get(k, "")).isoformat()
            where += f" AND at{op}?"
            args.append(days[k] + tail)
        except ValueError:
            days[k] = ""
    if request.args.get("excel"):
        rows = con().execute(f"SELECT * FROM activity WHERE {where} ORDER BY id DESC LIMIT 50000", args)
        log("Tải nhật ký về Excel")
        return send_file(excel.activity_book(rows), mimetype=XLSX, as_attachment=True,
                         download_name=f"nhat-ky-{db.now()[:10]}.xlsx", max_age=0)
    total = con().execute(f"SELECT COUNT(*) FROM activity WHERE {where}", args).fetchone()[0]
    rows = con().execute(f"SELECT * FROM activity WHERE {where} ORDER BY id DESC LIMIT ? OFFSET ?",
                         args + [PAGE, (page - 1) * PAGE]).fetchall()
    people = con().execute("SELECT id, full_name, username, deleted FROM users ORDER BY deleted<>'', full_name").fetchall()
    return render_template("activity.html", rows=rows, people=people, who=who, days=days, total=total, page=page,
                           pages=(total + PAGE - 1) // PAGE)


# ---------- Tải danh sách nhân viên ----------

@app.get("/quan-tri/tai-khoan/mau-excel")
@admin_only
def staff_template():
    return send_file(excel.staff_template(list(db.halls(con())), db.levels(con())), mimetype=XLSX, as_attachment=True,
                     download_name="Mau-danh-sach-nhan-vien.xlsx", max_age=0)


STAFF_KEYS = ("username", "full_name", "title", "level", "role", "email", "hall")


def check_staff(rows):
    """Kiểm tra từng dòng và so với tài khoản đang có. Trả về (người mới, người thay đổi, số giữ nguyên, lỗi)."""
    halls, levels, in_use = list(db.halls(con())), db.levels(con()), db.halls_in_use(con())
    have = {u["username"].lower(): u for u in con().execute("SELECT * FROM users WHERE deleted=''")}
    new, changed, same, errors, seen = [], [], 0, [], {}
    for x in rows:
        x = {k: " ".join(str(x.get(k) or "").split()) for k in STAFF_KEYS} | {"line": int(x.get("line") or 0)}
        bad = []
        uid = x["username"].lower()
        if not re.fullmatch(r"[\w.\-@]{1,40}", x["username"]):
            bad.append(f"ID “{x['username']}” chỉ gồm chữ, số, . _ - @" if x["username"] else "thiếu ID")
        elif uid in seen:
            bad.append(f"ID {x['username']} đã có ở dòng {seen[uid]}")
        seen.setdefault(uid, x["line"])
        if not x["full_name"]:
            bad.append("thiếu họ và tên")
        if len(x["full_name"]) > 80 or len(x["title"]) > 80:
            bad.append("họ tên hoặc chức vụ quá dài")
        if x["level"] and x["level"] not in levels:
            bad.append(f"level “{x['level']}” không có trong danh sách ({', '.join(levels)})")
        role = excel.role_of(x["role"]) if x["role"] else None
        if not role:
            bad.append(f"vai trò “{x['role']}” không có trong mẫu" if x["role"] else "thiếu vai trò")
        if x["email"] and not EMAIL.fullmatch(x["email"]):
            bad.append(f"mail “{x['email']}” chưa đúng")
        everywhere = excel.norm(x["hall"]) in ("ca2", "ca2hall", "cahai", "cahaihall", "tatca", "moihall", "all")
        hall = next((h for h in halls if excel.norm(h) == excel.norm(x["hall"])), "") if x["hall"] else ""
        number = re.search(r"hall(\d+)$", excel.norm(x["role"]))      # ví dụ "Head hall 1"
        if x["hall"] and not hall and not everywhere:
            bad.append(f"hall “{x['hall']}” chưa có trong Cài đặt")
        elif number and not hall:
            hall = next((h for h in halls if excel.norm(h) == f"hall{number[1]}"), "")
            if not hall:
                bad.append(f"Hall {number[1]} chưa có trong Cài đặt")
        old = have.get(uid)
        if x["hall"] or hall:
            covered = "" if everywhere else f"|{hall}|"
        elif old:                           # file không ghi Hall: giữ phân quyền đang có
            covered = old["halls"]
        elif role in ("warehouse", "head_maint"):
            covered = ""
        else:                               # mới dùng một hall thì mặc định là hall đó
            covered = f"|{in_use[0]}|" if len(in_use) == 1 else None
        if covered is None:
            bad.append("thiếu Hall")
        if bad:
            errors.append(f"Dòng {x['line']}: {', '.join(bad)}.")
            continue
        rec = {"username": old["username"] if old else x["username"], "full_name": x["full_name"], "title": x["title"],
               "level": x["level"], "role": role, "email": x["email"] or (old["email"] if old else ""),
               "halls": covered}
        if not old:
            new.append(rec)
        else:
            diff = [k for k in rec if rec[k] != old[k]]
            if diff:
                changed.append(dict(rec, id=old["id"], diff=diff, old=dict(old)))
            else:
                same += 1
    return new, changed, same, errors


@app.route("/quan-tri/tai-khoan/nhap-excel", methods=["GET", "POST"])
@admin_only
def staff_import():
    if request.method == "GET":
        return render_template("staff_import.html", errors=[])
    try:
        if request.form.get("rows"):        # bước xác nhận: dữ liệu đọc ở bước trước, kiểm tra lại từ đầu
            rows = json.loads(request.form["rows"])
            if not isinstance(rows, list) or not all(isinstance(x, dict) for x in rows):
                abort(400)
        else:
            file = request.files.get("file")
            if not file or not file.filename:
                raise excel.ExcelError("Chọn file danh sách nhân viên.")
            rows = excel.read_staff(file)
        new, changed, same, errors = check_staff(rows)
    except (excel.ExcelError, ValueError) as e:
        text = str(e) if isinstance(e, excel.ExcelError) else "Dữ liệu không hợp lệ. Tải lại file."
        return render_template("staff_import.html", errors=[text]), 422
    if errors:
        return render_template("staff_import.html", more=max(0, len(errors) - 30), errors=errors[:30]), 422
    if not request.form.get("rows"):
        no_mail = [x["full_name"] for x in new + changed if x["role"] in flow.APPROVER_ROLES and not x["email"]]
        return render_template("staff_preview.html", new=new, changed=changed, same=same, no_mail=no_mail, total=len(db.halls(con())),
                               rows=json.dumps(rows, ensure_ascii=False))
    created = [(x["username"], x["full_name"], temp_password()) for x in new]
    hashes = [new_password_hash(pw) for _, _, pw in created]
    cols = ("full_name", "title", "level", "role", "email", "halls")
    try:
        with db.write(con()):
            before = set(flow.stuck(con()))
            for x in changed:
                con().execute(f"UPDATE users SET {','.join(c + '=?' for c in cols)} WHERE id=?",
                              [x[c] for c in cols] + [x["id"]])
            for x, h in zip(new, hashes):
                con().execute(f"INSERT INTO users(username,{','.join(cols)},pw_hash,must_change) VALUES(?,?,?,?,?,?,?,?,1)",
                              [x["username"]] + [x[c] for c in cols] + [h])
            left = sorted(set(flow.stuck(con())) - before)
            if left:
                raise flow.FlowError(f"Danh sách này đổi vai trò của người duyệt duy nhất cho phiếu {', '.join(left[:5])}. "
                                     "Duyệt xong phiếu đó hoặc thêm người duyệt khác trước. Chưa có gì được lưu.")
    except flow.FlowError as e:
        return render_template("staff_import.html", errors=[str(e)]), 409
    log("Nhập danh sách nhân viên", f"{len(created)} tài khoản mới, {len(changed)} tài khoản thay đổi")
    if not created:
        flash(f"Đã cập nhật {len(changed)} tài khoản.")
        return redirect(url_for("users"))
    data = base64.b64encode(excel.password_sheet(created)).decode()
    return render_template("staff_done.html", created=created, updated=len(changed), xlsx=f"data:{XLSX};base64,{data}")


SECRETS = ("graph_secret", "smtp_pass", "stock_pass")
MAIL_KEYS = ("mail_mode", "mail_from", "graph_tenant", "graph_client", "smtp_host", "smtp_port", "smtp_security",
             "smtp_user")
OTHER_KEYS = ("base_url", "remind_urgent", "remind_normal", "remind_from", "remind_to", "stock_url", "stock_user")


@app.route("/quan-tri/cai-dat", methods=["GET", "POST"])
@admin_only
def config():
    cfg, errors = db.settings(con()), []
    if request.method == "POST":
        f = request.form
        new_cfg = {k: f.get(k, "").strip() for k in MAIL_KEYS + OTHER_KEYS}
        for k in ("base_url", "stock_url"):
            new_cfg[k] = new_cfg[k].rstrip("/")
        try:
            halls = db.parse_halls(f.get("halls", ""))
        except ValueError:
            halls = None
            errors.append("Ghi mỗi hall một dòng, dạng “Hall 1: KS, VK, TOOLROOM”. Ít nhất một hall có khu vực.")
        if not re.fullmatch(r"https?://[^\s/]+(/\S*)?", new_cfg["base_url"]):
            errors.append("Địa chỉ phần mềm phải bắt đầu bằng http:// hoặc https://.")
        if new_cfg["mail_mode"] not in ("off", "graph", "smtp") or new_cfg["smtp_security"] not in ("starttls", "ssl", "none"):
            abort(400)
        if new_cfg["mail_mode"] != "off" and not EMAIL.fullmatch(new_cfg["mail_from"]):
            errors.append("Điền hộp thư dùng để gửi.")
        if new_cfg["smtp_port"] and not (new_cfg["smtp_port"].isascii() and new_cfg["smtp_port"].isdigit()
                                         and 0 < int(new_cfg["smtp_port"]) < 65536):
            errors.append("Cổng SMTP phải là số, thường là 587 hoặc 25.")
        if halls:
            used = {r[0] for r in con().execute("SELECT DISTINCT hall FROM requests WHERE status='open'")}
            for r in con().execute("SELECT * FROM users WHERE active=1"):
                used |= set(flow.hall_list(r))
            gone = sorted(used - set(halls))
            if gone:
                errors.append(f"{', '.join(gone)} đang có tài khoản hoặc phiếu dùng nên chưa đổi tên hay bỏ được.")
        for k in ("remind_urgent", "remind_normal", "remind_from", "remind_to"):
            if not re.fullmatch(r"\d{1,3}", new_cfg[k]):
                errors.append("Giờ nhắc duyệt phải là số giờ, ghi 0 để tắt nhắc.")
                break
        if new_cfg["stock_url"] and not re.fullmatch(r"https?://[^\s/]+", new_cfg["stock_url"]):
            errors.append("Địa chỉ Trung tâm Vật tư có dạng http://192.168.1.20:3000.")
        elif new_cfg["stock_url"] and not (new_cfg["stock_user"] and (f.get("stock_pass") or cfg.get("stock_pass"))):
            errors.append("Điền tài khoản và mật khẩu để kết nối Trung tâm Vật tư.")
        levels = db.parse_levels(f.get("levels", ""))
        units = [x.upper() for x in db.parse_levels(f.get("units", ""))]
        for name, values in (("level", levels), ("đơn vị", units)):
            if not values or len(",".join(values)) > 250 or any('"' in x or len(x) > 20 for x in values):
                errors.append(f"Ghi các {name}, cách nhau bằng dấu phẩy.")
        if new_cfg["mail_mode"] == "graph" and not (new_cfg["graph_tenant"] and new_cfg["graph_client"]
                                                    and (f.get("graph_secret") or cfg.get("graph_secret"))):
            errors.append("Điền đủ Tenant ID, Client ID và Client secret.")
        if new_cfg["mail_mode"] == "smtp" and not new_cfg["smtp_host"]:
            errors.append("Điền máy chủ SMTP.")
        if not errors:
            with db.write(con()):
                for k, v in new_cfg.items():
                    db.set_setting(con(), k, v)
                db.set_setting(con(), "halls", "\n".join(f"{h}: {', '.join(a)}" for h, a in halls.items()))
                db.set_setting(con(), "levels", ", ".join(levels))
                db.set_setting(con(), "units", ", ".join(units))
                for k in SECRETS:           # để trống = giữ mật khẩu cũ
                    if f.get(k):
                        db.set_setting(con(), k, f[k].strip() if k == "graph_secret" else f[k])
            mailer.wake.set()
            jobs.sync_now.set()
            log("Đổi cài đặt phần mềm")
            flash("Đã lưu cài đặt.")
            return redirect(url_for("config"))
        cfg = dict(cfg, **new_cfg, halls=f.get("halls", ""), levels=f.get("levels", ""), units=f.get("units", ""))
    has = {k: bool(cfg.get(k)) for k in SECRETS}
    return render_template("config.html", c=cfg, has=has, errors=errors), 422 if errors else 200


@app.post("/quan-tri/thu-mail")
@admin_only
def test_mail():
    to = request.form.get("to", "").strip()
    if not EMAIL.fullmatch(to):
        flash("Điền địa chỉ nhận mail thử.", "error")
    else:
        try:
            mailer.deliver(db.settings(con()), g.user["full_name"], to, "Mail thử từ phần mềm đặt vật tư",
                           "<p>Phần mềm đặt vật tư đã gửi mail được. Các cấp duyệt sẽ nhận thông báo từ hộp thư này.</p>")
            flash(f"Máy chủ đã nhận mail thử gửi tới {to}. Kiểm tra hộp thư đến và mục Junk.")
        except mailer.MailError as e:
            flash(f"Chưa gửi được mail thử. {e}", "error")
    return redirect(url_for("config"))


@app.get("/quan-tri/mail")
@admin_only
def mails():
    rows = con().execute("SELECT m.*, r.code FROM mails m LEFT JOIN requests r ON r.id=m.request_id "
                         "ORDER BY m.id DESC LIMIT 200").fetchall()
    return render_template("mails.html", rows=rows)


@app.post("/quan-tri/mail/gui-lai")
@admin_only
def resend():
    ids = [int(i) for i in request.form.getlist("id") if i.isascii() and i.isdigit()]
    if db.settings(con()).get("mail_mode", "off") == "off":
        flash("Bật gửi mail trong Cài đặt trước.", "error")
    elif not ids:
        flash("Chọn mail cần gửi lại.", "error")
    else:
        with db.write(con()):
            for i in ids:
                con().execute("UPDATE mails SET status='pending', attempts=0, next_try=?, error='' "
                              "WHERE id=? AND status<>'sent'", (db.now(), i))
        mailer.wake.set()
        flash(f"Đang gửi lại {len(ids)} mail.")
    return redirect(url_for("mails"))


# ---------- Danh mục vật tư và tồn kho ----------

def can_edit_catalog():
    return g.user["role"] == "warehouse" or g.user["is_admin"]


@app.get("/vat-tu")
def materials():
    q = request.args.get("q", "").strip()[:60]
    page = max(1, request.args.get("trang", 1, type=int))
    total = stock.count(con(), q)
    rows = stock.search(con(), q, PAGE, (page - 1) * PAGE) if total else []
    return render_template("materials.html", rows=rows, q=q, page=page, total=total, pages=(total + PAGE - 1) // PAGE,
                           can_edit=can_edit_catalog(), sync=stock.status(con()),
                           linked=bool(db.settings(con()).get("stock_url")), filled=stock.has_catalog(con()))


@app.post("/vat-tu/nhap-excel")
def materials_import():
    if not can_edit_catalog():
        abort(403)
    file = request.files.get("file")
    try:
        if not file or not file.filename:
            raise excel.ExcelError("Chọn file Excel.")
        n, has_qty, skipped = stock.import_excel(con(), file, bool(request.form.get("whole")))
        log("Nhập danh mục vật tư từ Excel", f"{n} mã")
        flash(f"Đã cập nhật {n} mã" + (" và tồn kho" if has_qty else "") + "."
              + (f" Bỏ qua {skipped} dòng không đọc được số lượng." if skipped else ""))
    except excel.ExcelError as e:
        flash(str(e), "error")
    return redirect(url_for("materials"))


@app.post("/vat-tu/dong-bo")
def materials_sync():
    if not can_edit_catalog():
        abort(403)
    stock.sync(con())
    kind, text, _ = stock.status(con()) or ("error", "Chưa cài kết nối Trung tâm Vật tư.", "")
    flash(f"Đã lấy tồn kho từ Trung tâm Vật tư: {text}." if kind == "ok" else text, "message" if kind == "ok" else "error")
    return redirect(url_for("materials"))


# ---------- Duyệt thay ----------

@app.route("/duyet-thay", methods=["GET", "POST"])
def delegation():
    is_admin, today = bool(g.user["is_admin"]), db.now()[:10]
    if g.user["role"] not in flow.CAN_DELEGATE and not is_admin:
        abort(403)
    marks = ",".join("?" * len(flow.CAN_DELEGATE))
    people = con().execute(f"SELECT * FROM users WHERE active=1 AND role IN ({marks}) ORDER BY full_name",
                           flow.CAN_DELEGATE).fetchall()
    errors, f = [], request.form
    if request.method == "POST":
        who = {p["id"]: p for p in people}
        src = f.get("from_id", 0, type=int) if is_admin else g.user["id"]
        dst, start, end = f.get("to_id", 0, type=int), f.get("start", ""), f.get("end", "")
        if src not in who:
            errors.append("Chọn người nhờ duyệt thay.")
        if dst not in who or dst == src:
            errors.append("Chọn người duyệt thay.")
        try:
            date.fromisoformat(start), date.fromisoformat(end)
            if end < start or end < today:
                errors.append("Ngày kết thúc phải từ hôm nay và không trước ngày bắt đầu.")
        except ValueError:
            errors.append("Chọn ngày bắt đầu và ngày kết thúc.")
        if not errors and con().execute(
                "SELECT 1 FROM delegations WHERE from_id=? AND cancelled=0 AND start_day<=? AND end_day>=?",
                (src, end, start)).fetchone():
            errors.append("Đã có người duyệt thay trong khoảng ngày này. Kết thúc đợt cũ trước.")
        if not errors:
            with db.write(con()):
                new_id = con().execute(
                    "INSERT INTO delegations(from_id,to_id,start_day,end_day,created_by,created_at) VALUES(?,?,?,?,?,?)",
                    (src, dst, start, end, g.user["full_name"], db.now())).lastrowid
                jobs.tell_delegate(con(), new_id)
            log("Giao duyệt thay", f"{who[src]['full_name']} giao cho {who[dst]['full_name']}, {start} đến {end}")
            mailer.wake.set()
            flash(f"{who[dst]['full_name']} sẽ duyệt thay từ {flow.fmt_date(start)} đến hết {flow.fmt_date(end)}. "
                  + (told([who[dst]["full_name"]]) if who[dst]["email"] else "Người này chưa có mail, bạn báo trực tiếp nhé."))
            return redirect(url_for("delegation"))
    rows = con().execute(
        "SELECT d.*, a.full_name AS from_name, a.role AS from_role, b.full_name AS to_name FROM delegations d "
        "JOIN users a ON a.id=d.from_id JOIN users b ON b.id=d.to_id WHERE ? OR d.from_id=? OR d.to_id=? "
        "ORDER BY d.id DESC LIMIT 100", (is_admin, g.user["id"], g.user["id"])).fetchall()
    return render_template("delegation.html", people=people, rows=rows, errors=errors, f=f, today=today,
                           is_admin=is_admin), 422 if errors else 200


@app.post("/duyet-thay/<int:d_id>/ket-thuc")
def end_delegation(d_id):
    d = con().execute("SELECT * FROM delegations WHERE id=?", (d_id,)).fetchone()
    if not d:
        abort(404)
    if not g.user["is_admin"] and d["from_id"] != g.user["id"]:
        abort(403)
    con().execute("UPDATE delegations SET cancelled=1 WHERE id=?", (d_id,))
    log("Kết thúc duyệt thay")
    flash("Đã kết thúc duyệt thay. Phiếu mới sẽ gửi về người duyệt chính.")
    return redirect(url_for("delegation"))


# ---------- Báo cáo ----------

def report_args():
    if g.user["role"] not in flow.APPROVER_ROLES and not g.user["is_admin"]:
        abort(403)
    today = datetime.now(db.VN).date()
    days = {}
    for k, default in (("tu", today - timedelta(days=89)), ("den", today)):
        try:
            days[k] = date.fromisoformat(request.args.get(k, "")).isoformat()
        except ValueError:
            days[k] = default.isoformat()
    hall = request.args.get("hall", "")
    return days["tu"], days["den"], hall if hall in db.halls(con()) else ""


@app.get("/bao-cao")
def report_page():
    start, end, hall = report_args()
    return render_template("report.html", d=report.build(con(), g.user, start, end, hall), start=start, end=end,
                           hall=hall, halls=list(db.halls(con())))


@app.get("/bao-cao/excel")
def report_excel():
    start, end, hall = report_args()
    d = report.build(con(), g.user, start, end, hall, 1000)
    data = excel.report_book(d, f"Từ {flow.fmt_date(start)} đến {flow.fmt_date(end)}" + (f", {hall}" if hall else ""))
    log("Tải báo cáo về Excel", f"{start} đến {end}")
    return send_file(data, mimetype=XLSX, as_attachment=True, download_name=f"bao-cao-{start}-{end}.xlsx", max_age=0)


# ---------- Khởi động ----------

def lan_ip():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def server_name():
    """Tên máy để người khác mở phần mềm; tên có dấu thì dùng IP."""
    name = socket.gethostname()
    return name if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.\-]*", name) else lan_ip()


def prepare():
    db.init()
    key = db.DATA / "secret.key"
    if not key.exists():
        key.write_text(secrets.token_hex(32))
    app.secret_key = key.read_text().strip()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=[logging.FileHandler(db.DATA / "vattu.log", encoding="utf-8"), logging.StreamHandler()])


def run(host="0.0.0.0"):
    from waitress import serve
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", PORT)) == 0:
            raise SystemExit(f"Cong {PORT} dang duoc dung. Phan mem co the da chay roi, hay thu mo http://localhost:{PORT}")
    jobs.start()
    print(f"\n  Phan mem dat vat tu dang chay.\n  May nay:   http://localhost:{PORT}")
    if host == "0.0.0.0":
        print(f"  May khac:  http://{server_name()}:{PORT}  (hoac http://{lan_ip()}:{PORT})")
    print("  Giu cua so nay mo. Dong cua so la phan mem dung.\n", flush=True)
    serve(app, host=host, port=PORT, threads=12, max_request_body_size=app.config["MAX_CONTENT_LENGTH"])


if __name__ == "__main__":
    prepare()
    run()
