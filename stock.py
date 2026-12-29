"""Danh mục mã SAP và tồn kho: tìm mã, nhập từ Excel, đồng bộ với app Trung tâm Vật tư."""
import csv
import http.cookiejar
import io
import json
import re
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

import db
import excel
import flow


class StockError(Exception):
    """Lỗi có câu giải thích để hiện cho người dùng."""


def plain(s):
    """'Vòng bi' -> 'vong bi': tìm không phân biệt dấu và hoa thường."""
    s = unicodedata.normalize("NFD", str(s).replace("Đ", "D").replace("đ", "d"))
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def clean_code(s):
    return re.sub(r"\s", "", str(s)).upper()


def has_catalog(con):
    return con.execute("SELECT 1 FROM materials LIMIT 1").fetchone() is not None


def known(con, code):
    return con.execute("SELECT 1 FROM materials WHERE code=?", (code,)).fetchone() is not None


def get(con, code):
    return con.execute("SELECT * FROM materials WHERE code=?", (code,)).fetchone()


def search(con, q, limit=8, offset=0):
    """Mọi từ đều phải có trong mã, tên, mã máy hoặc vị trí. Chưa có danh mục thì tìm trong các phiếu cũ."""
    words = plain(q).split()[:6]
    where = " AND ".join(["search LIKE ? ESCAPE '\\'"] * len(words)) or "1=1"
    args = ["%" + re.sub(r"([\\%_])", r"\\\1", w) + "%" for w in words]
    if has_catalog(con):
        return con.execute(
            f"SELECT * FROM materials WHERE {where} ORDER BY (code=?) DESC, (code LIKE ?) DESC, code LIMIT ? OFFSET ?",
            args + [clean_code(q), re.sub(r"[%_]", "", clean_code(q)) + "%", limit, offset]).fetchall()
    rows = con.execute("SELECT sap_code AS code, name, unit, NULL AS stock, '' AS bins, MAX(id) FROM items "
                       "GROUP BY sap_code ORDER BY MAX(id) DESC LIMIT 2000").fetchall()
    return [r for r in rows if all(w in plain(f"{r['code']} {r['name']}") for w in words)][offset:offset + limit]


def count(con, q):
    words = plain(q).split()[:6]
    where = " AND ".join(["search LIKE ? ESCAPE '\\'"] * len(words)) or "1=1"
    return con.execute(f"SELECT COUNT(*) FROM materials WHERE {where}",
                       ["%" + re.sub(r"([\\%_])", r"\\\1", w) + "%" for w in words]).fetchone()[0]


def duplicates(con, code, exclude=0):
    """Các phiếu khác đang chờ duyệt hoặc chưa giao có cùng mã."""
    return con.execute(
        "SELECT r.id, r.code, r.status, r.stage, i.area, r.hall, r.requester_id, i.qty, i.unit, i.state "
        "FROM items i JOIN requests r ON r.id=i.request_id WHERE i.sap_code=? AND r.id<>? AND "
        "(r.status='open' OR (r.status='done' AND i.state NOT IN ('delivered','dropped'))) ORDER BY r.id DESC LIMIT 5",
        (code, exclude)).fetchall()


def dup_text(d):
    state = f"chờ {flow.label(d['stage'])}" if d["status"] == "open" else flow.TRACK[d["state"]].lower()
    return f"{d['code']}: {flow.fmt_qty(d['qty'])} {d['unit']} cho {d['area']}, {state}"


def decimal(v):
    """Số dạng chữ như lưu trong phiếu: 1.5, 10."""
    return f"{v:.4f}".rstrip("0").rstrip(".")


def number(v):
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return s.replace(".", ",")


PLAN = ("part_no", "order_type", "reorder", "min_lot")       # số liệu đặt hàng của từng mã


# ---------- Ghi danh mục ----------

def save(con, rows, with_stock, whole):
    """Thêm hoặc cập nhật mã. whole=True: file là toàn bộ kho, mã không có trong file được tính tồn 0."""
    t = db.now()
    with db.write(con):
        if with_stock and whole:
            con.execute("UPDATE materials SET stock=0, bins='', stock_at=? WHERE stock IS NOT NULL", (t,))
        for code, x in rows.items():
            old = con.execute("SELECT * FROM materials WHERE code=?", (code,)).fetchone()
            name = x["name"] or (old["name"] if old else "")
            unit = x["unit"] or (old["unit"] if old else "")
            machines = x.get("machines") or (old["machines"] if old else "")
            plan = [x.get(k) or (old[k] if old else "") for k in PLAN]
            if with_stock:
                stock, bins, at = x["stock"], ", ".join(x["bins"][:6]), t
            else:
                stock, bins, at = (old["stock"], old["bins"], old["stock_at"]) if old else (None, "", "")
            con.execute("INSERT OR REPLACE INTO materials(code,name,unit,stock,bins,machines,search,stock_at,"
                        "part_no,order_type,reorder,min_lot) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        [code, name, unit, stock, bins, machines, plain(f"{code} {name} {machines} {bins} {plan[0]}"),
                         at] + plan)
    return len(rows)


def collect(rows):
    """Gộp nhiều dòng (nhiều Bin) của cùng một mã. rows: (mã, tên, đơn vị, tồn, bin, máy, số liệu đặt hàng)."""
    out = {}
    for code, name, unit, qty, bin_, machines, plan in rows:
        x = out.setdefault(code, {"name": name, "unit": unit, "stock": 0.0, "bins": [], "machines": machines, **plan})
        for k in PLAN:
            x[k] = x.get(k) or plan.get(k, "")
        x["name"] = x["name"] or name
        x["unit"] = x["unit"] or unit
        if qty and unit == x["unit"]:           # không cộng hai đơn vị khác nhau
            x["stock"] += qty
            if qty > 0 and bin_ and bin_ not in x["bins"]:
                x["bins"].append(bin_)
    return out


ALIASES = {"material": "code", "materialnumber": "code", "materialcode": "code", "masap": "code", "sap": "code",
           "mavattu": "code", "sapcode": "code",
           "materialdescription": "name", "description": "name", "shorttext": "name", "tenvattu": "name",
           "motavattu": "name", "mota": "name", "ten": "name",
           "baseunitofmeasure": "unit", "baseunit": "unit", "unitofmeasure": "unit", "uom": "unit", "unit": "unit",
           "donvi": "unit", "donvitinh": "unit", "dvt": "unit",
           "availablestock": "qty", "availablequantity": "qty", "tonkho": "qty", "ton": "qty", "unrestricted": "qty",
           "partno": "part_no", "partnumber": "part_no", "manufacturerpartnumber": "part_no", "maphutung": "part_no",
           "ordertype": "order_type", "typeorder": "order_type", "mrptype": "order_type", "kieudathang": "order_type",
           "reorderpoint": "reorder", "diemdathanglai": "reorder",
           "minlotsize": "min_lot", "minimumlotsize": "min_lot", "lodathangtoithieu": "min_lot",
           "storagebin": "bin", "bin": "bin", "vitribin": "bin", "vitri": "bin"}


def import_excel(con, file, whole):
    """Nhập danh mục hoặc file tồn LX02. Trả về (số mã, có cột tồn không, số dòng bỏ qua)."""
    wb = excel.open_book(file, 40, 800)
    rows, h, cols = excel.find_table(wb, {"code", "name"}, ALIASES, 200_000)
    if rows is None:
        raise excel.ExcelError("Không thấy cột Mã SAP và Tên vật tư (Material, Material Description).")
    has_qty, out, skipped = "qty" in cols, [], 0
    for row in rows[h + 1:]:
        cell = {k: row[i] if i < len(row) else None for k, i in cols.items()}
        code = clean_code(excel.cell_text(cell["code"])) if cell["code"] is not None else ""
        if not code:
            continue
        qty = quantity(cell["qty"]) if has_qty and cell["qty"] is not None else 0
        if qty is None or len(code) > 40:
            skipped += 1
            continue
        text = {k: excel.cell_text(cell[k]) if cell.get(k) is not None else "" for k in ("name", "unit", "bin")}
        plan = {k: excel.cell_text(cell[k])[:60] if cell.get(k) is not None else "" for k in ("part_no", "order_type")}
        for k in ("reorder", "min_lot"):
            v = quantity(cell[k]) if cell.get(k) is not None and cell[k].value not in (None, "") else None
            plan[k] = "" if v is None else decimal(v)
        out.append((code, text["name"][:200], text["unit"][:20], qty, text["bin"][:40], "", plan))
    if not out:
        raise excel.ExcelError("File không có dòng vật tư nào đọc được.")
    if skipped > len(out):
        raise excel.ExcelError("Phần lớn dòng có số lượng không đọc được. Kiểm tra cột tồn kho là dạng số.")
    return save(con, collect(out), has_qty, whole), has_qty, skipped


def quantity(c):
    v = c.value
    if v is None or v == "":
        return 0.0
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    s = re.sub(r"\s", "", str(v))
    if "," in s and "." in s:                   # dấu đứng sau là dấu thập phân
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif re.fullmatch(r"-?\d+[.,]\d{3}", s):    # '1.000' có thể là 1 hoặc 1000: không đoán
        return None
    try:
        return float(s.replace(",", "."))
    except ValueError:
        return None


# ---------- Đồng bộ với Trung tâm Vật tư ----------

def fetch(cfg):
    """Đăng nhập bằng tài khoản chỉ xem và lấy toàn bộ tồn kho."""
    base = cfg.get("stock_url", "").rstrip("/")
    # Địa chỉ nội bộ: không đi qua proxy ra internet của công ty.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                         urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(path, body=None):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json", "X-LX02-Request": "1"})
        try:
            with opener.open(req, timeout=60) as r:
                return r.read(100 * 1024 * 1024)
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", "replace")
            try:
                text = json.loads(raw).get("error", "")
            except ValueError:
                text = ""
            raise StockError(f"Trung tâm Vật tư trả lời: {text or f'lỗi {e.code}'}") from None
        except OSError as e:
            raise StockError("Không kết nối được tới Trung tâm Vật tư. Kiểm tra địa chỉ, và Máy chính đã bật "
                             f"“Cho phép truy cập bằng trình duyệt” chưa. ({getattr(e, 'reason', e)})") from None

    call("/api/login", {"id": cfg.get("stock_user", ""), "password": cfg.get("stock_pass", "")})
    try:
        me = json.loads(call("/api/me"))
        if me.get("must"):
            raise StockError("Tài khoản này còn dùng mật khẩu mặc định. Đăng nhập Trung tâm Vật tư đổi mật khẩu trước.")
        if me.get("scope"):
            raise StockError("Tài khoản này chỉ xem được một phần kho. Dùng tài khoản xem toàn kho.")
        table = list(csv.reader(io.StringIO(call("/api/stock.csv").decode("utf-8-sig"))))
    except (ValueError, UnicodeDecodeError):
        raise StockError("Địa chỉ này không phải app Trung tâm Vật tư.") from None
    finally:
        try:
            call("/api/logout", {})
        except StockError:
            pass
    head = [excel.norm(c) for c in table[0]] if table else []
    want = {"code": "masap", "name": "tenvattu", "unit": "donvi", "qty": "soluong", "bin": "vitribin"}
    if not all(v in head for v in want.values()):
        raise StockError("Bản Trung tâm Vật tư này xuất dữ liệu khác mẫu đã biết. Báo người hỗ trợ.")
    at = {k: head.index(v) for k, v in want.items()}
    bm = head.index("bmno") if "bmno" in head else None
    extra = {"part_no": "maphutung", "order_type": "kieudathang", "reorder": "diemdathanglai", "min_lot": "lodathangtoithieu"}
    extra = {k: head.index(v) for k, v in extra.items() if v in head}
    rows = []
    for line in table[1:]:
        if len(line) < len(head):
            continue
        # App kho thêm dấu ' trước chữ bắt đầu bằng = + - @ để Excel không hiểu nhầm.
        v = [re.sub(r"^'(?=\s*[=+\-@])", "", c).strip() for c in line]
        try:
            qty = float(v[at["qty"]] or 0)
        except ValueError:
            continue
        code = clean_code(v[at["code"]])
        plan = {k: v[i][:60] for k, i in extra.items()}
        for k in ("reorder", "min_lot"):
            try:
                plan[k] = decimal(float(plan[k])) if plan.get(k) else ""
            except ValueError:
                plan[k] = ""
        if code:
            rows.append((code, v[at["name"]][:200], v[at["unit"]][:20], qty, v[at["bin"]][:40],
                         v[bm][:300] if bm is not None else "", plan))
    if not rows:
        raise StockError("Trung tâm Vật tư chưa có dòng tồn kho nào nên giữ nguyên số cũ.")
    return collect(rows)


def sync(con):
    """Trả về số mã. Lỗi thì giữ nguyên tồn cũ và ghi lại lý do."""
    cfg = db.settings(con)
    if not cfg.get("stock_url"):
        return 0
    try:
        n = save(con, fetch(cfg), True, True)
        note = ("ok", f"{n} mã")
    except StockError as e:
        n, note = 0, ("error", str(e))
    with db.write(con):
        db.set_setting(con, "stock_status", json.dumps([note[0], note[1], db.now()], ensure_ascii=False))
    return n


def status(con):
    raw = db.settings(con).get("stock_status")
    return json.loads(raw) if raw else None
