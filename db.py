"""Cơ sở dữ liệu SQLite: bảng, kết nối, cài đặt, sao lưu."""
import os
import re
import sqlite3
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Bản .exe tự giải nén vào thư mục tạm, nên dữ liệu phải nằm cạnh file .exe chứ không cạnh mã nguồn.
HOME = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
DATA = Path(os.environ.get("VATTU_DATA") or HOME / "data")
DB_FILE = DATA / "vattu.db"
PHOTOS = DATA / "photos"
DEFAULT_HALLS = "Hall 1: KS, VK, TOOLROOM\nHall 2:"      # Hall 2 chưa có khu vực: phân quyền trước được, chưa đặt vật tư
REMIND = {"remind_urgent": "4", "remind_normal": "24", "remind_from": "6", "remind_to": "22"}
DEFAULT_UNITS = "PC, PAK, M, L, ROL, CAR"
DEFAULT_LEVELS = "9, 12, 13, 14, 16"      # cấp bậc nhân viên
VN = timezone(timedelta(hours=7))

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY,
  username TEXT NOT NULL UNIQUE COLLATE NOCASE,
  full_name TEXT NOT NULL,
  email TEXT NOT NULL DEFAULT '',
  role TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL DEFAULT '',
  level TEXT NOT NULL DEFAULT '',
  halls TEXT NOT NULL DEFAULT '',   -- '|Hall 1|'; để trống = mọi hall
  is_admin INTEGER NOT NULL DEFAULT 0,
  active INTEGER NOT NULL DEFAULT 1,
  pw_hash TEXT NOT NULL,
  must_change INTEGER NOT NULL DEFAULT 0,
  session_ver INTEGER NOT NULL DEFAULT 1,
  last_seen TEXT NOT NULL DEFAULT '',
  deleted TEXT NOT NULL DEFAULT '');          -- ngày xóa; tài khoản đã có phiếu thì chỉ ẩn để giữ lịch sử
CREATE TABLE IF NOT EXISTS requests(
  id INTEGER PRIMARY KEY,
  code TEXT NOT NULL UNIQUE,
  submit_key TEXT NOT NULL UNIQUE,
  requester_id INTEGER NOT NULL REFERENCES users(id),
  hall TEXT NOT NULL,
  area TEXT NOT NULL DEFAULT '',
  first_stage INTEGER NOT NULL DEFAULT 1,   -- nhân viên kho lập phiếu thì bắt đầu từ Sup (2)
  machine TEXT NOT NULL DEFAULT '',
  purpose TEXT NOT NULL,
  needed_by TEXT NOT NULL,
  urgent INTEGER NOT NULL DEFAULT 0,
  stage INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'open',
  version INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  stage_since TEXT NOT NULL,
  last_remind TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_req ON requests(status, stage);
CREATE TABLE IF NOT EXISTS items(
  id INTEGER PRIMARY KEY,
  request_id INTEGER NOT NULL REFERENCES requests(id),
  pos INTEGER NOT NULL,
  sap_code TEXT NOT NULL,
  name TEXT NOT NULL,
  qty TEXT NOT NULL,
  unit TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL DEFAULT '',            -- đặt hàng sau khi duyệt: '', ordered, arrived, delivered, dropped
  po TEXT NOT NULL DEFAULT '',
  eta TEXT NOT NULL DEFAULT '',
  day TEXT NOT NULL DEFAULT '',
  area TEXT NOT NULL DEFAULT '',
  part_no TEXT NOT NULL DEFAULT '',
  supplier TEXT NOT NULL DEFAULT '',
  order_type TEXT NOT NULL DEFAULT '',
  reorder TEXT NOT NULL DEFAULT '',
  min_lot TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_items_req ON items(request_id);
CREATE INDEX IF NOT EXISTS ix_items_sap ON items(sap_code);
CREATE TABLE IF NOT EXISTS photos(
  id INTEGER PRIMARY KEY,
  request_id INTEGER NOT NULL REFERENCES requests(id),
  item_id INTEGER REFERENCES items(id),
  filename TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_photo ON photos(request_id);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY,
  request_id INTEGER NOT NULL REFERENCES requests(id),
  user_id INTEGER NOT NULL REFERENCES users(id),
  user_name TEXT NOT NULL,
  action TEXT NOT NULL,
  from_stage INTEGER NOT NULL,
  to_stage INTEGER NOT NULL,
  comment TEXT NOT NULL DEFAULT '',
  at TEXT NOT NULL,
  for_name TEXT NOT NULL DEFAULT '');        -- duyệt thay ai
CREATE INDEX IF NOT EXISTS ix_ev ON events(request_id);
CREATE TABLE IF NOT EXISTS activity(
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL,                  -- không ràng buộc khóa ngoại: xóa tài khoản vẫn giữ nhật ký
  user_name TEXT NOT NULL,
  action TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '',
  ip TEXT NOT NULL DEFAULT '',
  device TEXT NOT NULL DEFAULT '',
  at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_activity_user ON activity(user_id, id);
CREATE INDEX IF NOT EXISTS ix_activity_at ON activity(at);
CREATE TABLE IF NOT EXISTS delegations(
  id INTEGER PRIMARY KEY,
  from_id INTEGER NOT NULL REFERENCES users(id),
  to_id INTEGER NOT NULL REFERENCES users(id),
  start_day TEXT NOT NULL,
  end_day TEXT NOT NULL,
  cancelled INTEGER NOT NULL DEFAULT 0,
  notified INTEGER NOT NULL DEFAULT 0,
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS materials(
  code TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  unit TEXT NOT NULL,
  stock REAL,                                -- trống = chưa biết tồn
  bins TEXT NOT NULL DEFAULT '',
  machines TEXT NOT NULL DEFAULT '',
  search TEXT NOT NULL,
  stock_at TEXT NOT NULL DEFAULT '',
  part_no TEXT NOT NULL DEFAULT '',
  order_type TEXT NOT NULL DEFAULT '',
  reorder TEXT NOT NULL DEFAULT '',
  min_lot TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS mails(
  id INTEGER PRIMARY KEY,
  request_id INTEGER REFERENCES requests(id),
  to_name TEXT NOT NULL,
  to_addr TEXT NOT NULL,
  subject TEXT NOT NULL,
  html TEXT NOT NULL,
  status TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  next_try TEXT NOT NULL,
  error TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  sent_at TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_mail ON mails(status, next_try);
"""


def now():
    """Giờ Việt Nam, dạng chữ so sánh được."""
    return datetime.now(VN).strftime("%Y-%m-%d %H:%M:%S")


def connect():
    con = sqlite3.connect(DB_FILE, timeout=15, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


ADDED = [("requests", "last_remind"), ("items", "state"), ("items", "po"), ("items", "eta"), ("events", "for_name")]
ADDED += [("users", "last_seen"), ("users", "deleted")]
LINE_ADDED = ("day", "area", "part_no", "supplier", "order_type", "reorder", "min_lot")
ADDED += [("items", c) for c in LINE_ADDED] + [("materials", c) for c in ("part_no", "order_type", "reorder", "min_lot")]


def migrate(con):
    """Nâng cấp dữ liệu của các bản trước, có sao lưu trước khi đổi."""
    cols = {r["name"] for r in con.execute("PRAGMA table_info(requests)")}
    if not cols:
        return
    have = {t: {r["name"] for r in con.execute(f"PRAGMA table_info({t})")} for t, _ in ADDED}
    missing = [(t, c) for t, c in ADDED if have[t] and c not in have[t]]
    if not missing:
        return
    (DATA / "backup").mkdir(exist_ok=True)
    copy = sqlite3.connect(DATA / "backup" / f"truoc-khi-nang-cap-{now()[:10]}.db")
    con.backup(copy)
    copy.close()
    if "area" not in cols:
        _halls_from_v1(con)
    with write(con):
        for table, col in missing:
            con.execute(f"ALTER TABLE {table} ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
        if ("items", "day") in missing:         # phiếu cũ ghi ngày và khu vực chung cho cả phiếu
            con.execute("UPDATE items SET day=(SELECT substr(created_at,1,10) FROM requests r WHERE r.id=request_id), "
                        "area=(SELECT area FROM requests r WHERE r.id=request_id)")


def _halls_from_v1(con):
    """Bản đầu tiên coi KS, VK, TOOLROOM là các hall; nay chúng là khu vực nằm trong Hall 1."""
    with write(con):
        old = [h for h in settings(con).get("halls", "").split("\n") if h] or ["KS", "VK", "TOOLROOM"]
        con.execute("ALTER TABLE requests ADD COLUMN area TEXT NOT NULL DEFAULT ''")
        con.execute("ALTER TABLE requests ADD COLUMN first_stage INTEGER NOT NULL DEFAULT 1")
        con.execute("ALTER TABLE users ADD COLUMN title TEXT NOT NULL DEFAULT ''")
        con.execute("ALTER TABLE users ADD COLUMN level TEXT NOT NULL DEFAULT ''")
        con.execute("UPDATE requests SET area=hall, hall='Hall 1'")
        con.execute("UPDATE users SET halls='|Hall 1|' WHERE halls<>''")
        set_setting(con, "halls", "Hall 1: " + ", ".join(old))


def init():
    PHOTOS.mkdir(parents=True, exist_ok=True)
    con = connect()
    con.execute("PRAGMA journal_mode=WAL")
    migrate(con)
    con.executescript(SCHEMA)
    con.execute("INSERT OR IGNORE INTO settings VALUES('halls',?)", (DEFAULT_HALLS,))
    con.execute("INSERT OR IGNORE INTO settings VALUES('levels',?)", (DEFAULT_LEVELS,))
    if con.execute("INSERT OR IGNORE INTO settings VALUES('co_hall_2','1')").rowcount and len(halls(con)) == 1:
        set_setting(con, "halls", settings(con)["halls"] + "\nHall 2:")      # bản trước chỉ có một hall
    con.execute("INSERT OR IGNORE INTO settings VALUES('units',?)", (DEFAULT_UNITS,))
    con.executemany("INSERT OR IGNORE INTO settings VALUES(?,?)", REMIND.items())
    con.close()


@contextmanager
def write(con):
    """Giao dịch ghi: lỗi ở giữa thì không lưu gì cả."""
    con.execute("BEGIN IMMEDIATE")
    try:
        yield con
    except BaseException:
        con.execute("ROLLBACK")
        raise
    con.execute("COMMIT")


def settings(con):
    return {r["key"]: r["value"] for r in con.execute("SELECT key, value FROM settings")}


def set_setting(con, key, value):
    con.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value))


def parse_halls(text):
    """'Hall 1: KS, VK' mỗi dòng một hall -> {'Hall 1': ['KS', 'VK']}. Hall chưa dùng thì để trống sau dấu hai chấm."""
    out = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        name, colon, areas = line.partition(":")
        name = " ".join(name.split())
        areas = list(dict.fromkeys(" ".join(a.split()) for a in areas.split(",") if a.strip()))
        if not name or not colon or name in out or any(len(x) > 40 or re.search(r'[|"]', x) for x in [name] + areas):
            raise ValueError(line)
        out[name] = areas
    if not any(out.values()):
        raise ValueError(text)
    return out


def halls(con):
    return parse_halls(settings(con)["halls"])


def halls_in_use(con):
    return [h for h, areas in halls(con).items() if areas]


def parse_levels(text):
    return list(dict.fromkeys(" ".join(x.split()) for x in text.split(",") if x.strip()))


def units(con):
    return [x.upper() for x in parse_levels(settings(con)["units"])]


def levels(con):
    return parse_levels(settings(con)["levels"])


def prune_activity(con, days=365):
    """Nhật ký giữ một năm."""
    limit = (datetime.now(VN) - timedelta(days=days)).strftime("%Y-%m-%d")
    con.execute("DELETE FROM activity WHERE at<?", (limit,))


def daily_backup(keep=30):
    """Mỗi ngày một bản sao trong data/backup, giữ 30 bản gần nhất."""
    folder = DATA / "backup"
    folder.mkdir(exist_ok=True)
    target = folder / f"vattu-{now()[:10]}.db"
    if target.exists():
        return
    tmp = target.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    src, dst = connect(), sqlite3.connect(tmp)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    tmp.replace(target)
    for old in sorted(folder.glob("vattu-*.db"))[:-keep]:
        old.unlink()
