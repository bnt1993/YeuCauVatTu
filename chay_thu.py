"""Bản chạy thử: có sẵn tài khoản mẫu, dữ liệu riêng, chỉ mở được trên chính máy này."""
import os
import sys
from pathlib import Path

HOME = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
os.environ.setdefault("VATTU_DATA", str(HOME / "data-mau"))
os.environ["VATTU_TRIAL"] = "1"
os.environ.setdefault("VATTU_PORT", "8081")

import app  # noqa: E402
import db  # noqa: E402
import stock  # noqa: E402
from werkzeug.security import generate_password_hash  # noqa: E402

PASSWORD = "thu12345"
PEOPLE = [
    ("admin", "Quản trị mẫu", "", "", 1),
    ("nhanvien", "Nguyễn Văn Hùng", "requester", "|Hall 1|", 0),
    ("kho", "Lê Thị Mai", "warehouse", "", 0),
    ("sup-ca-1", "Phạm Đức Long", "sup", "|Hall 1|", 0),
    ("sup-ca-2", "Ngô Văn Tài", "sup", "|Hall 1|", 0),
    ("head-hall-1", "Trần Quốc Bảo", "head_hall", "|Hall 1|", 0),
    ("head-bt", "Võ Thanh Sơn", "head_maint", "", 0),
]

app.prepare()
con = db.connect()
if not con.execute("SELECT 1 FROM users").fetchone():
    pw = generate_password_hash(PASSWORD)
    with db.write(con):
        for username, name, role, halls, admin in PEOPLE:
            con.execute("INSERT INTO users(username,full_name,email,role,halls,is_admin,pw_hash) VALUES(?,?,?,?,?,?,?)",
                        (username, name, f"{username}@example.com", role, halls, admin, pw))
        db.set_setting(con, "base_url", f"http://localhost:{app.PORT}")
if not stock.has_catalog(con):
    stock.save(con, {code: dict(name=name, unit=unit, stock=qty, bins=[b] if b else [], machines="") for code, name, unit, qty, b in [
        ("10023451", "Vòng bi 6308-2RS", "PC", 12, "A-01-02"), ("10023460", "Vòng bi 6205-ZZ", "PC", 40, "A-01-03"),
        ("10017820", "Phớt chặn dầu 40x62x10", "PC", 0, ""), ("10030994", "Mỡ bôi trơn chịu nhiệt", "KG", 8.5, "C-03-01"),
        ("10041276", "Cảm biến tiệm cận M12", "PC", 3, "B-02-04")]}, True, True)
con.close()
print("\n  BAN CHAY THU. Mat khau chung: " + PASSWORD + "\n  Tai khoan: " + ", ".join(p[0] for p in PEOPLE))
if __name__ == "__main__":
    app.run("127.0.0.1")
