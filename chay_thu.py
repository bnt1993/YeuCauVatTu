"""Bản chạy thử: có sẵn tài khoản mẫu, dữ liệu riêng, chỉ mở được trên chính máy này."""
import os
from pathlib import Path

os.environ["VATTU_DATA"] = str(Path(__file__).resolve().parent / "data-mau")
os.environ.setdefault("VATTU_PORT", "8081")

import app  # noqa: E402
import db  # noqa: E402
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
con.close()
print("\n  BAN CHAY THU. Mat khau chung: " + PASSWORD + "\n  Tai khoan: " + ", ".join(p[0] for p in PEOPLE))
app.run("127.0.0.1")
