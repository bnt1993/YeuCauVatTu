"""Mẫu Excel và đọc file Excel: phiếu đặt vật tư, danh sách nhân viên."""
import io
import re
import unicodedata
import zipfile
from datetime import date, datetime

from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

import flow

FONT = "Arial"
INK, SOFT = "16324F", "42576A"
HEAD_FILL = PatternFill("solid", fgColor=INK)
INPUT_FILL = PatternFill("solid", fgColor="FFF8DD")
LINE = Border(*[Side(style="thin", color="B9C4CD")] * 4)
MAX_ROWS = 2000

ITEM_COLS = list(flow.LABELS.values())
STAFF_COLS = ["ID", "Họ và tên", "Chức vụ", "Level", "Vai trò", "Email"]


class ExcelError(Exception):
    """Lỗi có câu giải thích để hiện cho người dùng."""


def norm(s):
    """'Họ và tên' -> 'hovaten': so tên cột không phụ thuộc dấu, hoa thường, dấu cách."""
    s = unicodedata.normalize("NFD", str(s or "").replace("Đ", "D").replace("đ", "d"))
    return re.sub(r"[^a-z0-9]", "", s.lower())


# ---------- Tạo file mẫu ----------

def _bytes(wb):
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def _header(ws, row, names):
    for i, name in enumerate(names, 1):
        c = ws.cell(row, i, name)
        c.font, c.fill, c.border = Font(name=FONT, bold=True, color="FFFFFF"), HEAD_FILL, LINE
        c.alignment = Alignment(vertical="center")
    ws.row_dimensions[row].height = 24


def _inputs(ws, first, last, cols, text_cols=()):
    for r in range(first, last + 1):
        for i in range(1, cols + 1):
            c = ws.cell(r, i)
            c.font, c.fill, c.border = Font(name=FONT), INPUT_FILL, LINE
            if i in text_cols:
                c.number_format = "@"


def _widths(ws, widths):
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w


def _guide(wb, lines, cols, example):
    ws = wb.create_sheet("Hướng dẫn")
    ws.sheet_view.showGridLines = False
    ws["A1"] = "Cách điền"
    ws["A1"].font = Font(name=FONT, bold=True, size=14, color=INK)
    r = 2
    for r, text in enumerate(lines, 2):
        ws.cell(r, 1, text).font = Font(name=FONT)
    r += 2
    ws.cell(r, 1, "Ví dụ").font = Font(name=FONT, bold=True, color=INK)
    _header(ws, r + 1, cols)
    for k, row in enumerate(example, r + 2):
        for i, v in enumerate(row, 1):
            c = ws.cell(k, i, v)
            c.font, c.border = Font(name=FONT, italic=True, color=SOFT), LINE
    return ws


def request_template(areas, units):
    wb = Workbook()
    ws = wb.active
    ws.title = "Phiếu"
    _header(ws, 1, ITEM_COLS)
    _inputs(ws, 2, 61, len(ITEM_COLS), text_cols=(3, 4, 5, 6, 8, 11, 12))
    for r in range(2, 62):
        ws.cell(r, 1).number_format = "DD/MM/YYYY"
    pick = DataValidation(type="list", formula1='"' + ",".join(areas) + '"', allow_blank=True)
    qty = DataValidation(type="decimal", operator="greaterThan", formula1="0", allow_blank=True, showErrorMessage=True,
                         errorTitle="Qty need to order", error="Số lượng phải là số lớn hơn 0.")
    num = DataValidation(type="decimal", operator="greaterThanOrEqual", formula1="0", allow_blank=True,
                         showErrorMessage=True, errorTitle="Số", error="Nhập số từ 0 trở lên.")
    day = DataValidation(type="date", operator="greaterThan", formula1="45000", allow_blank=True, showErrorMessage=True,
                         errorTitle="Date", error="Nhập ngày, ví dụ 05/01/2027.")
    unit = DataValidation(type="list", formula1='"' + ",".join(units) + '"', allow_blank=True)     # mã có đơn vị khác vẫn ghi được
    unit.showErrorMessage = False
    for dv, cells in ((unit, "K2:K61"), (day, "A2:A61"), (pick, "B2:B61"), (qty, "G2:G61"), (num, "I2:J61")):
        if dv is not pick or len(dv.formula1) <= 255:
            ws.add_data_validation(dv)
            dv.add(cells)
    widths = [13, 13, 16, 38, 18, 20, 19, 12, 14, 14, 9, 32]
    _widths(ws, widths)
    ws.freeze_panes = "D2"
    g = _guide(wb, ["Mỗi file là một phiếu, tối đa 60 dòng. Điền các ô màu vàng ở sheet Phiếu.",
                    "Bắt buộc: Date, Area, SAP, Description, Qty need to order, Unit. Các cột khác có thể để trống.",
                    "SAP để dạng chữ để giữ số 0 ở đầu. Unit chọn trong danh sách: " + ", ".join(units) + ".",
                    "Mã đã có trong danh mục hoặc phiếu cũ thì phần mềm tự điền Description, Part No, Supplier, Order type, "
                    "Reorder point, Min lot size và Unit nếu để trống.",
                    "Chọn file ở trang Tạo phiếu. Phần mềm hiện các dòng để bạn kiểm tra và thêm ảnh trước khi gửi."],
               ITEM_COLS, [["29/12/2026", areas[0], "0010023451", "Vòng bi 6308-2RS", "6308-2RS", "SKF", 4, "PD", 5, 2, units[0],
                            "Hai đầu trục động cơ"],
                           ["29/12/2026", areas[0], "0010030994", "Mỡ bôi trơn chịu nhiệt", None, None, 1.5, "Z1", None, None,
                            units[-1], None]])
    _widths(g, widths)
    return _bytes(wb)


def staff_template(halls, levels):
    cols = STAFF_COLS + (["Hall"] if len(halls) > 1 else [])
    wb = Workbook()
    ws = wb.active
    ws.title = "Nhân viên"
    _header(ws, 1, cols)
    _inputs(ws, 2, 301, len(cols), text_cols=(1, 4))
    dv = DataValidation(type="list", formula1='"' + ",".join(flow.ROLES.values()) + '"', allow_blank=True,
                        showErrorMessage=True, errorTitle="Vai trò", error="Chọn một vai trò trong danh sách.")
    ws.add_data_validation(dv)
    dv.add(f"E2:E{MAX_ROWS}")
    lv = DataValidation(type="list", formula1='"' + ",".join(levels) + '"', allow_blank=True, showErrorMessage=True,
                        errorTitle="Level", error="Chọn một level trong danh sách.")
    ws.add_data_validation(lv)
    lv.add(f"D2:D{MAX_ROWS}")
    if len(halls) > 1:
        both = "Cả 2" if len(halls) == 2 else "Tất cả"
        hv = DataValidation(type="list", formula1='"' + ",".join(halls + [both]) + '"', allow_blank=True)
        ws.add_data_validation(hv)
        hv.add(f"G2:G{MAX_ROWS}")
    widths = [14, 28, 26, 10, 26, 34, 12]
    _widths(ws, widths[:len(cols)])
    ws.freeze_panes = "C2"
    lines = ["Mỗi dòng một người. ID dùng để đăng nhập, mỗi người một ID, không có dấu cách.",
             "Vai trò quyết định quyền trong phần mềm: " + ", ".join(flow.ROLES.values()) + ".",
             "Level là cấp bậc nhân viên: " + ", ".join(levels) + ". Chức vụ và Level không ảnh hưởng quyền duyệt.",
             "Email bắt buộc với người duyệt để nhận thông báo. Nhân viên yêu cầu nên có để biết khi phiếu bị trả về.",
             "Hall: " + ", ".join(halls) + (" hoặc Cả 2" if len(halls) == 2 else " hoặc Tất cả") + ". Người này chỉ thấy và duyệt phiếu của hall được chọn.",
             "Hai Sup hai ca: mỗi người một dòng, cùng vai trò Sup, cùng Hall.",
             "Tải lại file có ID đã tồn tại thì phần mềm cập nhật thông tin và giữ nguyên mật khẩu."]
    ex = [["NV001", "Nguyễn Văn Hùng", "Kỹ thuật viên", levels[0], "Nhân viên yêu cầu", "hung@congty.vn", halls[0]],
          ["NV015", "Phạm Đức Long", "Giám sát ca 1", levels[-1], "Sup", "long@congty.vn", halls[0]]]
    g = _guide(wb, lines, cols, [r[:len(cols)] for r in ex])
    _widths(g, widths[:len(cols)])
    return _bytes(wb)


def password_sheet(rows):
    wb = Workbook()
    ws = wb.active
    ws.title = "Mật khẩu tạm"
    _header(ws, 1, ["ID", "Họ và tên", "Mật khẩu tạm"])
    for r, row in enumerate(rows, 2):
        for i, v in enumerate(row, 1):
            c = ws.cell(r, i, v)
            c.data_type, c.number_format, c.font, c.border = "s", "@", Font(name=FONT), LINE
    _widths(ws, [16, 30, 22])
    ws.freeze_panes = "A2"
    return _bytes(wb).getvalue()


def activity_book(rows):
    wb = Workbook(write_only=True)
    ws = wb.create_sheet("Nhật ký")
    ws.append(["Thời gian", "Họ và tên", "Việc đã làm", "Chi tiết", "Địa chỉ IP", "Thiết bị"])
    for r in rows:
        line = []
        for v in (r["at"], r["user_name"], r["action"], r["detail"], r["ip"], r["device"]):
            c = WriteOnlyCell(ws, re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", v))
            c.data_type = "s"
            line.append(c)
        ws.append(line)
    return _bytes(wb)


def report_book(d, title):
    wb = Workbook()
    wb.remove(wb.active)

    def sheet(name, cols, rows, widths):
        ws = wb.create_sheet(name)
        ws["A1"] = f"{name}. {title}"
        ws["A1"].font = Font(name=FONT, bold=True, color=INK)
        _header(ws, 3, cols)
        for r, row in enumerate(rows, 4):
            for i, v in enumerate(row, 1):
                c = ws.cell(r, i, v)
                c.font, c.border = Font(name=FONT), LINE
                if isinstance(v, str):
                    c.data_type = "s"
                elif isinstance(v, float):
                    c.number_format = "0.##" if v % 1 else "0"
        _widths(ws, widths)
        ws.freeze_panes = "A4"

    sheet("Vật tư", ["Mã SAP", "Tên vật tư", "Số phiếu", "Tổng số lượng", "Đơn vị"],
          [[m["code"], m["name"], m["n"], m["qty"], m["unit"]] for m in d["materials"]], [18, 44, 12, 16, 10])
    sheet("Máy", ["Mã máy", "Khu vực", "Số phiếu", "Số dòng vật tư"],
          [[m["name"], m["area"], m["n"], m["lines"]] for m in d["machines"]], [20, 16, 12, 16])
    sheet("Nhà cung cấp", ["Supplier", "Số phiếu", "Số dòng vật tư"],
          [[m["name"], m["n"], m["lines"]] for m in d["suppliers"]], [30, 12, 16])
    sheet("Khu vực", ["Hall", "Khu vực", "Số phiếu", "Trong đó gấp"],
          [[m["hall"], m["name"], m["n"], m["urgent"]] for m in d["areas"]], [14, 18, 12, 14])
    sheet("Thời gian duyệt", ["Cấp duyệt", "Số lượt xử lý", "Chờ trung bình (giờ)", "Lâu nhất (giờ)", "Số lần trả về"],
          [[m["name"], m["n"], None if m["avg"] is None else round(m["avg"], 2),
            None if m["max"] is None else round(m["max"], 2), m["returned"]] for m in d["stages"]], [26, 16, 22, 18, 16])
    sheet("Theo tháng", ["Tháng", "Số phiếu"], [[m["name"], m["n"]] for m in d["months"]], [14, 12])
    return _bytes(wb)


# ---------- Đọc file ----------

def open_book(file, mb=10, raw_mb=150):
    data = file.read(mb * 1024 * 1024 + 1)
    if len(data) > mb * 1024 * 1024:
        raise ExcelError(f"File quá {mb} MB. Xóa bớt ảnh hoặc sheet thừa trong file.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > raw_mb * 1024 * 1024:
                raise ExcelError("File quá lớn để đọc.")
        return load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except ExcelError:
        raise
    except Exception:       # openpyxl báo nhiều loại lỗi khác nhau với file hỏng
        raise ExcelError("Không đọc được file. Dùng file .xlsx, nếu là .xls thì lưu lại thành .xlsx.") from None


def cell_text(c):
    """Nội dung ô dạng chữ. Mã 10023451 không thành '10023451.0', ô định dạng 00000 giữ số 0 ở đầu."""
    v = c.value
    if v is None or isinstance(v, bool):
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, int):
        fmt = str(getattr(c, "number_format", "") or "")
        return str(v).zfill(len(fmt)) if re.fullmatch(r"0+", fmt) else str(v)
    if isinstance(v, (datetime, date)):
        return v.strftime("%d/%m/%Y")
    return " ".join(str(v).split())


def qty_text(c):
    """Số trong Excel đã rõ ràng, nên viết lại sao cho không bị hiểu nhầm hàng nghìn."""
    v = c.value
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        s = f"{v:.4f}".rstrip("0").rstrip(".")
        return flow.qty_input(s)
    return cell_text(c)


def day_iso(c):
    v = c.value
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    m = re.fullmatch(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})", cell_text(c))
    try:
        return date(int(m[3]), int(m[2]), int(m[1])).isoformat() if m else ""
    except ValueError:
        return ""


def find_table(wb, need, aliases, most=MAX_ROWS):
    """Tìm sheet và dòng tiêu đề có đủ các cột cần thiết. Trả về (các dòng, số dòng tiêu đề, vị trí cột)."""
    for ws in wb.worksheets:
        if norm(ws.title) == "huongdan":
            continue
        ws.reset_dimensions()
        rows = list(ws.iter_rows(max_row=most + 20, max_col=30))
        for n, row in enumerate(rows[:20]):
            cols = {}
            for i, c in enumerate(row):
                key = aliases.get(norm(c.value))
                if key:
                    cols.setdefault(key, i)
            if need <= set(cols):
                return rows, n, cols
    return None, 0, {}


ITEM_ALIASES = {"date": "day", "ngay": "day", "area": "area", "khuvuc": "area",
                "masap": "sap", "sap": "sap", "sapcode": "sap", "mavattu": "sap", "material": "sap",
                "tenvattu": "name", "ten": "name", "mota": "name", "description": "name", "materialdescription": "name",
                "partno": "part", "partnumber": "part", "maphutung": "part", "supplier": "supplier", "nhacungcap": "supplier",
                "qtyneedtoorder": "qty", "soluong": "qty", "sl": "qty", "qty": "qty", "quantity": "qty",
                "ordertype": "otype", "typeorder": "otype", "kieudathang": "otype",
                "reorderpoint": "rop", "diemdathanglai": "rop", "minlotsize": "mls", "lodathangtoithieu": "mls",
                "donvi": "unit", "donvitinh": "unit", "dvt": "unit", "unit": "unit", "uom": "unit",
                "ghichu": "note", "note": "note"}
ITEM_KEYS = ("day", "area", "sap", "name", "part", "supplier", "qty", "otype", "rop", "mls", "unit", "note")


def read_request(file):
    """Đọc các dòng của phiếu theo mẫu, kèm số dòng trong file."""
    wb = open_book(file)
    rows, h, cols = find_table(wb, {"sap", "qty"}, ITEM_ALIASES)
    if rows is None:
        raise ExcelError("File không đúng mẫu: không thấy cột SAP và Qty need to order. Tải file mẫu rồi chép dữ liệu sang.")
    items = []
    for n, row in enumerate(rows[h + 1:], h + 2):
        x = {"line": n}
        for key in ITEM_KEYS:
            c = row[cols[key]] if key in cols and cols[key] < len(row) else None
            x[key] = "" if c is None or c.value is None else day_iso(c) if key == "day" \
                else qty_text(c) if key in ("qty", "rop", "mls") else cell_text(c)
        if x["sap"] or x["name"] or x["qty"]:
            items.append(x)
    if not items:
        raise ExcelError("File chưa có dòng vật tư nào.")
    return items


STAFF_ALIASES = {"id": "username", "manhanvien": "username", "manv": "username", "msnv": "username",
                 "hovaten": "full_name", "hoten": "full_name", "ten": "full_name",
                 "chucvu": "title", "level": "level", "capbac": "level", "vaitro": "role", "role": "role",
                 "email": "email", "mail": "email", "hall": "hall"}
ROLE_WORDS = {
    "requester": r"(nhanvien)?yeucau|nhanvien(yeucau)?(vattu)?|nguoiyeucau|requester",
    "warehouse": r"(nhanvien|quanly|thu)?kho|warehouse",
    "sup": r"sup(ervisor)?(ca\d|hall\d+)*|giamsat",
    "head_hall": r"head(of)?hall\d*",
    "head_maint": r"head(of)?(maintenance|maint|baotri|bophan)|truongbophan(baotri)?|hom",
}


def role_of(text):
    t = norm(text)
    return next((role for role, pat in ROLE_WORDS.items() if re.fullmatch(pat, t)), None)


def read_staff(file):
    """Đọc danh sách nhân viên. Trả về các dòng dạng chữ, kèm số dòng trong file để báo lỗi."""
    wb = open_book(file)
    rows, h, cols = find_table(wb, {"username", "full_name", "role"}, STAFF_ALIASES)
    if rows is None:
        raise ExcelError("File không đúng mẫu: cần có cột ID, Họ và tên, Vai trò. Tải file mẫu rồi chép dữ liệu sang.")
    out = []
    for n, row in enumerate(rows[h + 1:], h + 2):
        x = {k: cell_text(row[i]) if i < len(row) else "" for k, i in cols.items()}
        if any(x.values()):
            out.append(dict(x, line=n))
    if not out:
        raise ExcelError("File chưa có nhân viên nào.")
    if len(out) > MAX_ROWS:
        raise ExcelError(f"Mỗi file tối đa {MAX_ROWS} người. Tách thành nhiều file.")
    return out
