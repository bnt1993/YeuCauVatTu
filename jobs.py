"""Việc chạy nền: gửi mail, nhắc duyệt, báo người duyệt thay, đồng bộ tồn kho, sao lưu."""
import logging
import threading
from datetime import datetime, timedelta

from markupsafe import escape

import db
import flow
import mailer
import stock

log = logging.getLogger("vattu.jobs")
sync_now = threading.Event()
SYNC_MINUTES = 15


def _hours(cfg, key):
    try:
        return max(0, float(cfg.get(key, "0").replace(",", ".")))
    except ValueError:
        return 0


def _digest(con, cfg, person, subject, intro, reqs, button_all):
    """Một mail gom nhiều phiếu, để người bận không nhận hàng loạt mail."""
    base = cfg.get("base_url", "").rstrip("/")
    cell = "padding:8px 10px;border:1px solid #b9c4cd;text-align:left;vertical-align:top"
    rows = "".join(
        f"<tr><td style='{cell}'><a href='{escape(base)}/phieu/{r['id']}' style='color:#16324f;font-weight:600'>"
        f"{escape(r['code'])}</a></td><td style='{cell}'>{'<b style=color:#b3261e>GẤP</b> ' if r['urgent'] else ''}"
        f"{escape(r['purpose'])}<br><span style='color:#4c6072'>{escape(r['area'])}, {escape(r['requester_name'])}</span></td>"
        f"<td style='{cell}'>{flow.fmt_date(r['created_at'])}</td><td style='{cell}'>"
        f"{r['stage_since'][11:16]} {flow.fmt_date(r['stage_since'])}</td></tr>" for r in reqs)
    table = (f"<table style='border-collapse:collapse;width:100%;font-size:14px;margin:0 0 20px'>"
             f"<tr style='background:#e9edf0'><th style='{cell}'>Phiếu</th><th style='{cell}'>Nội dung</th>"
             f"<th style='{cell}'>Ngày tạo</th><th style='{cell}'>Chờ từ</th></tr>{rows}</table>") if reqs else ""
    html = ("<div style='font-family:Segoe UI,Arial,sans-serif;font-size:15px;line-height:1.5;color:#16324f;max-width:680px'>"
            f"<p style='margin:0 0 16px'>Chào {escape(person['full_name'])},</p><p style='margin:0 0 16px'>{intro}</p>{table}"
            f"<p style='margin:0'><a href='{escape(base)}/phieu?loc=cho-toi' style='display:inline-block;background:#16324f;"
            f"color:#ffffff;padding:11px 20px;text-decoration:none;font-weight:600'>{button_all}</a></p></div>")
    t = db.now()
    con.execute("INSERT INTO mails(request_id,to_name,to_addr,subject,html,status,next_try,created_at) "
                "VALUES(NULL,?,?,?,?,?,?,?)",
                (person["full_name"], person["email"], subject, html,
                 "held" if cfg.get("mail_mode", "off") == "off" else "pending", t, t))


OPEN = ("SELECT r.*, u.full_name AS requester_name FROM requests r JOIN users u ON u.id=r.requester_id "
        "WHERE r.status='open' ORDER BY r.urgent DESC, r.stage_since")


def remind(con):
    """Nhắc các phiếu chờ quá lâu, lặp lại sau mỗi khoảng, chỉ trong giờ cho phép."""
    cfg = db.settings(con)
    now = datetime.now(db.VN).replace(tzinfo=None)
    if cfg.get("mail_mode", "off") == "off" or not _hours(cfg, "remind_from") <= now.hour < _hours(cfg, "remind_to"):
        return 0
    wait = {1: _hours(cfg, "remind_urgent"), 0: _hours(cfg, "remind_normal")}
    if not any(wait.values()):
        return 0
    late = [r for r in con.execute(OPEN) if wait[r["urgent"]] and datetime.fromisoformat(
        max(r["stage_since"], r["last_remind"])) + timedelta(hours=wait[r["urgent"]]) <= now]
    if not late:
        return 0
    groups = {}
    for r in late:
        if r["stage"]:
            people = flow.receivers(con, r["stage"], r["hall"])
        else:
            people = con.execute("SELECT * FROM users WHERE id=? AND active=1", (r["requester_id"],)).fetchall()
        for p in people:
            if p["email"]:
                groups.setdefault((p["email"].lower(), bool(r["stage"])), (p, []))[1].append(r)
    with db.write(con):
        for (_, approving), (p, reqs) in groups.items():
            n = len(reqs)
            if approving:
                _digest(con, cfg, p, f"[Nhắc duyệt] {n} phiếu đặt vật tư đang chờ anh/chị",
                        f"{n} phiếu đặt vật tư dưới đây đang chờ anh/chị duyệt. Người yêu cầu chưa thể nhận vật tư "
                        "cho tới khi phiếu được duyệt.", reqs, "Mở danh sách chờ duyệt")
            else:
                _digest(con, cfg, p, f"[Nhắc sửa] {n} phiếu đặt vật tư đang chờ anh/chị sửa",
                        f"{n} phiếu dưới đây đã bị trả về và đang chờ anh/chị sửa. Nếu không cần nữa, anh/chị hủy phiếu "
                        "để khỏi nhận nhắc.", reqs, "Mở phiếu cần sửa")
        con.executemany("UPDATE requests SET last_remind=? WHERE id=?", [(db.now(), r["id"]) for r in late])
    return len(groups)


def start_delegations(con):
    """Khi một đợt duyệt thay bắt đầu, báo người thay các phiếu đang chờ sẵn."""
    cfg = db.settings(con)
    if cfg.get("mail_mode", "off") == "off":
        return
    rows = con.execute(f"SELECT d.*, f.full_name AS from_name, f.role, f.halls FROM delegations d "
                       f"JOIN users f ON f.id=d.from_id WHERE d.notified=0 AND {flow.DELEGATION_ON}",
                       flow.today2()).fetchall()
    for d in rows:
        to = con.execute("SELECT * FROM users WHERE id=? AND active=1", (d["to_id"],)).fetchone()
        reqs = [r for r in con.execute(OPEN) if r["stage"] and flow.STAGE_OF.get(d["role"]) == r["stage"]
                and flow.covers(d, r["hall"])]
        with db.write(con):
            con.execute("UPDATE delegations SET notified=1 WHERE id=?", (d["id"],))
            if to and to["email"] and reqs:
                _digest(con, cfg, to, f"[Duyệt thay] {len(reqs)} phiếu đang chờ, thay {d['from_name']}",
                        f"Anh/chị đang duyệt thay {escape(d['from_name'])} đến hết ngày {flow.fmt_date(d['end_day'])}. "
                        f"{len(reqs)} phiếu dưới đây đang chờ sẵn.", reqs, "Mở danh sách chờ duyệt")


def tell_delegate(con, d_id):
    """Báo ngay cho người được nhờ, kể cả khi đợt duyệt thay chưa bắt đầu."""
    d = con.execute("SELECT d.*, f.full_name AS from_name, f.role FROM delegations d JOIN users f ON f.id=d.from_id "
                    "WHERE d.id=?", (d_id,)).fetchone()
    to = con.execute("SELECT * FROM users WHERE id=?", (d["to_id"],)).fetchone()
    if to["email"]:
        _digest(con, db.settings(con), to, f"[Duyệt thay] {d['from_name']} nhờ anh/chị duyệt phiếu đặt vật tư",
                f"{escape(d['from_name'])} ({flow.ROLES[d['role']]}) nhờ anh/chị duyệt thay phiếu đặt vật tư từ "
                f"{flow.fmt_date(d['start_day'])} đến hết {flow.fmt_date(d['end_day'])}. Trong thời gian này, phiếu mới sẽ "
                "được gửi thẳng cho anh/chị.", [], "Mở phần mềm đặt vật tư")


def _loop(name, step, event, seconds):
    while True:
        event.clear()
        try:
            con = db.connect()
            try:
                step(con)
            finally:
                con.close()
        except Exception:
            log.exception("Lỗi ở việc chạy nền %s", name)
        event.wait(seconds)


def _mail_step(con):
    for job in (start_delegations, remind):
        try:
            job(con)
        except Exception:           # lỗi nhắc duyệt không được chặn mail thông báo
            log.exception("Lỗi ở %s", job.__name__)
    mailer.run_once(con)
    db.daily_backup()
    db.prune_activity(con)


def start():
    threading.Thread(target=_loop, args=("mail", _mail_step, mailer.wake, 20), daemon=True).start()
    threading.Thread(target=_loop, args=("tồn kho", stock.sync, sync_now, SYNC_MINUTES * 60), daemon=True).start()
