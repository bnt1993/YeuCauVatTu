"""Quy trình duyệt. Muốn đổi tên hoặc thứ tự cấp duyệt thì sửa danh sách STAGES."""
import re

from markupsafe import escape

import db

# Vị trí trong danh sách chính là số cấp; cấp 0 là người yêu cầu.
STAGES = [
    ("requester", "Nhân viên yêu cầu"),
    ("warehouse", "Nhân viên kho"),
    ("sup", "Sup"),
    ("head_hall", "Head of Hall"),
    ("head_maint", "Head of Maintenance"),
]
ROLES = dict(STAGES)
STAGE_OF = {role: i for i, (role, _) in enumerate(STAGES)}
LAST = len(STAGES) - 1
APPROVER_ROLES = [role for role, _ in STAGES[1:]]
ALL_HALLS = ("warehouse", "head_maint")   # các vai trò chung cho mọi hall
CREATORS = ("requester", "warehouse")     # các vai trò được lập phiếu


class FlowError(Exception):
    """Lỗi có câu giải thích để hiện cho người dùng."""


def label(stage):
    return STAGES[stage][1] if stage <= LAST else "Hoàn tất"


def hall_list(user):
    return [h for h in user["halls"].split("|") if h]


def covers(user, hall):
    """Người này có phụ trách hall đó không? Để trống là mọi hall."""
    return not user["halls"] or f"|{hall}|" in user["halls"]


def approvers(con, stage, hall):
    """Mọi người có quyền duyệt cấp này. Hai Sup hai ca đều nằm trong danh sách, ai đang trực thì duyệt."""
    people = con.execute("SELECT * FROM users WHERE active=1 AND role=? ORDER BY full_name",
                         (STAGES[stage][0],)).fetchall()
    return [p for p in people if covers(p, hall)]


def require_approver(con, stage, hall):
    people = approvers(con, stage, hall)
    if not people:
        raise FlowError(f"Chưa có tài khoản {label(stage)} cho {hall}. "
                        "Báo quản trị thêm tài khoản rồi thử lại.")
    return people


def can_act(user, req):
    """Người này có đang giữ quyền duyệt phiếu không?"""
    return (req["status"] == "open" and req["stage"] >= 1
            and STAGE_OF.get(user["role"]) == req["stage"]
            and covers(user, req["hall"]))


def first_stage(user):
    """Phiếu do nhân viên kho lập đi thẳng tới Sup, để không ai tự duyệt phiếu của mình."""
    return 2 if user["role"] == "warehouse" else 1


def back_stage(req):
    """Cấp ngay trước cấp đang giữ phiếu."""
    return 0 if req["stage"] <= req["first_stage"] else req["stage"] - 1


def can_edit(user, req):
    return req["status"] == "open" and req["stage"] == 0 and req["requester_id"] == user["id"]


def can_cancel(user, req):
    return can_edit(user, req) or (bool(user["is_admin"]) and req["status"] == "open")


def can_view(user, req):
    if user["is_admin"] or req["requester_id"] == user["id"]:
        return True
    return STAGE_OF.get(user["role"], 0) >= 1 and covers(user, req["hall"])


def scope_sql(user):
    """Điều kiện SQL tương ứng với can_view."""
    if user["is_admin"]:
        return "1=1", []
    if STAGE_OF.get(user["role"], 0) >= 1:
        mine = hall_list(user)
        if mine:
            return f"r.hall IN ({','.join('?' * len(mine))})", mine
        return "1=1", []
    return "r.requester_id=?", [user["id"]]


def mine_sql(user):
    """Điều kiện SQL cho các phiếu đang chờ chính người này: duyệt, hoặc sửa phiếu của mình."""
    stage = STAGE_OF.get(user["role"], 0)
    sql, args = "(r.stage=0 AND r.requester_id=?)", [user["id"]]
    if stage:
        scope, more = scope_sql(dict(user, is_admin=0))
        sql, args = f"({sql} OR (r.stage=? AND {scope}))", args + [stage] + more
    return "r.status='open' AND " + sql, args


def _event(con, req_id, user, action, src, dst, comment=""):
    con.execute("INSERT INTO events(request_id,user_id,user_name,action,from_stage,to_stage,comment,at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (req_id, user["id"], user["full_name"], action, src, dst, comment, db.now()))


def _items(con, req_id, items):
    """Ghi lại các dòng vật tư kèm ảnh. Trả về tên file ảnh không còn dùng để xóa sau."""
    con.execute("UPDATE photos SET item_id=NULL WHERE request_id=?", (req_id,))
    con.execute("DELETE FROM items WHERE request_id=?", (req_id,))
    for pos, x in enumerate(items, 1):
        item_id = con.execute(
            "INSERT INTO items(request_id,pos,sap_code,name,qty,unit,note) VALUES(?,?,?,?,?,?,?)",
            (req_id, pos, x["sap_code"], x["name"], x["qty"], x["unit"], x["note"])).lastrowid
        for pid in x["keep"]:
            con.execute("UPDATE photos SET item_id=? WHERE id=? AND request_id=?", (item_id, pid, req_id))
        for name in x["new_photos"]:
            con.execute("INSERT INTO photos(request_id,item_id,filename) VALUES(?,?,?)", (req_id, item_id, name))
    unused = [r["filename"] for r in con.execute(
        "SELECT filename FROM photos WHERE request_id=? AND item_id IS NULL", (req_id,))]
    con.execute("DELETE FROM photos WHERE request_id=? AND item_id IS NULL", (req_id,))
    return unused


def _move(con, req, stage, status="open"):
    """Chuyển cấp; nếu phiếu đã đổi từ lúc người dùng mở trang thì dừng."""
    cur = con.execute(
        "UPDATE requests SET stage=?, status=?, version=version+1, stage_since=? "
        "WHERE id=? AND version=? AND status='open'",
        (stage, status, db.now(), req["id"], req["version"]))
    if cur.rowcount != 1:
        raise FlowError("Phiếu này vừa được xử lý ở nơi khác. Đây là trạng thái mới nhất.")


def get(con, req_id):
    return con.execute(
        "SELECT r.*, u.full_name AS requester_name FROM requests r "
        "JOIN users u ON u.id=r.requester_id WHERE r.id=?", (req_id,)).fetchone()


def get_items(con, req_id):
    items = [dict(r) for r in con.execute("SELECT * FROM items WHERE request_id=? ORDER BY pos", (req_id,))]
    for i in items:
        i["photos"] = [r["id"] for r in con.execute("SELECT id FROM photos WHERE item_id=? ORDER BY id", (i["id"],))]
    return items


def create(con, user, head, items, submit_key):
    with db.write(con):
        dup = con.execute("SELECT id FROM requests WHERE submit_key=? AND requester_id=?",
                          (submit_key, user["id"])).fetchone()
        if dup:                       # bấm gửi hai lần: trả về phiếu đã tạo
            return dup["id"], None
        first = first_stage(user)
        for stage in range(first, LAST + 1):
            require_approver(con, stage, head["hall"])
        t = db.now()
        prefix = f"VT-{t[:4]}-"
        last = con.execute("SELECT MAX(CAST(substr(code,?) AS INTEGER)) FROM requests WHERE code LIKE ?",
                           (len(prefix) + 1, prefix + "%")).fetchone()[0] or 0
        cur = con.execute(
            "INSERT INTO requests(code,submit_key,requester_id,hall,area,machine,purpose,needed_by,urgent,"
            "stage,first_stage,created_at,stage_since) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (f"{prefix}{last + 1:04d}", submit_key, user["id"], head["hall"], head["area"], head["machine"],
             head["purpose"], head["needed_by"], head["urgent"], first, first, t, t))
        req_id = cur.lastrowid
        _items(con, req_id, items)
        _event(con, req_id, user, "submit", 0, first)
        return req_id, notify_next(con, req_id, user)


def _changes(old_req, old_items, head, items):
    """Tóm tắt người yêu cầu đã sửa gì, để cấp duyệt khỏi phải dò lại."""
    out = []
    if old_req["purpose"] != head["purpose"]:
        out.append("đổi mục đích")
    if old_req["needed_by"] != head["needed_by"]:
        out.append(f"cần trước {fmt_date(old_req['needed_by'])} → {fmt_date(head['needed_by'])}")
    if (old_req["hall"], old_req["area"]) != (head["hall"], head["area"]):
        out.append(f"khu vực {old_req['area']} ({old_req['hall']}) → {head['area']} ({head['hall']})")
    if old_req["machine"] != head["machine"]:
        out.append(f"mã máy {old_req['machine'] or 'trống'} → {head['machine'] or 'trống'}")
    if bool(old_req["urgent"]) != bool(head["urgent"]):
        out.append("chuyển thành gấp" if head["urgent"] else "bỏ gấp")
    a = {x["sap_code"]: x for x in old_items}
    b = {x["sap_code"]: x for x in items}
    for code in a:
        if code not in b:
            out.append(f"bỏ {code}")
    for code, x in b.items():
        if code not in a:
            out.append(f"thêm {code} ({fmt_qty(x['qty'])} {x['unit']})")
            continue
        y = a[code]
        if (y["qty"], y["unit"]) != (x["qty"], x["unit"]):
            out.append(f"{code}: {fmt_qty(y['qty'])} {y['unit']} → {fmt_qty(x['qty'])} {x['unit']}")
        if y["name"] != x["name"]:
            out.append(f"{code}: đổi tên thành “{x['name']}”")
        if y["note"] != x["note"]:
            out.append(f"{code}: đổi ghi chú")
        if x["new_photos"]:
            out.append(f"{code}: thêm {len(x['new_photos'])} ảnh")
        if set(y["photos"]) - set(x["keep"]):
            out.append(f"{code}: bỏ {len(set(y['photos']) - set(x['keep']))} ảnh")
    return "Đã sửa: " + "; ".join(out) if out else "Gửi lại, không sửa nội dung"


def resubmit(con, user, req_id, version, head, items):
    with db.write(con):
        req = get(con, req_id)
        if not can_edit(user, req) or req["version"] != version:
            raise FlowError("Phiếu này không còn ở trạng thái chờ bạn sửa.")
        first = first_stage(user)
        for stage in range(first, LAST + 1):
            require_approver(con, stage, head["hall"])
        summary = _changes(req, get_items(con, req_id), head, items)
        con.execute("UPDATE requests SET purpose=?, needed_by=?, urgent=?, hall=?, area=?, machine=?, first_stage=? WHERE id=?",
                    (head["purpose"], head["needed_by"], head["urgent"], head["hall"], head["area"], head["machine"],
                     first, req_id))
        unused = _items(con, req_id, items)
        _move(con, req, first)
        _event(con, req_id, user, "submit", 0, first, summary)
        return notify_next(con, req_id, user, summary), unused


def approve(con, user, req_id, version, comment):
    with db.write(con):
        req = get(con, req_id)
        if not can_act(user, req) or req["version"] != version:
            raise FlowError("Phiếu này vừa được xử lý ở nơi khác. Đây là trạng thái mới nhất.")
        src = req["stage"]
        if src == LAST:
            _move(con, req, LAST + 1, "done")
            _event(con, req_id, user, "approve", src, LAST + 1, comment)
            return notify_done(con, req_id, user, comment)
        require_approver(con, src + 1, req["hall"])
        _move(con, req, src + 1)
        _event(con, req_id, user, "approve", src, src + 1, comment)
        return notify_next(con, req_id, user, comment)


def send_back(con, user, req_id, version, comment):
    """Từ chối: phiếu quay về cấp ngay trước đó."""
    if not comment:
        raise FlowError("Ghi lý do trả về để cấp trước biết cần xem lại điều gì.")
    with db.write(con):
        req = get(con, req_id)
        if not can_act(user, req) or req["version"] != version:
            raise FlowError("Phiếu này vừa được xử lý ở nơi khác. Đây là trạng thái mới nhất.")
        src = req["stage"]
        dst = back_stage(req)
        if dst:
            require_approver(con, dst, req["hall"])
        _move(con, req, dst)
        _event(con, req_id, user, "return", src, dst, comment)
        return notify_back(con, req_id, user, src, comment)


def cancel(con, user, req_id, version, comment):
    with db.write(con):
        req = get(con, req_id)
        if not can_cancel(user, req) or req["version"] != version:
            raise FlowError("Không hủy được phiếu này ở trạng thái hiện tại.")
        _move(con, req, req["stage"], "cancelled")
        _event(con, req_id, user, "cancel", req["stage"], req["stage"], comment)


def stuck(con):
    """Phiếu đang mở mà cấp hiện tại không còn ai duyệt."""
    return [r["code"] for r in con.execute("SELECT * FROM requests WHERE status='open' AND stage>=1")
            if not approvers(con, r["stage"], r["hall"])]


# ---------- Mail thông báo ----------

def fmt_date(s):
    return f"{s[8:10]}/{s[5:7]}/{s[:4]}" if s else ""


def fmt_qty(s):
    return str(s).replace(".", ",")


def qty_input(s):
    """Số lượng để điền vào ô nhập: '1.125' thành '1,1250' để không bị hiểu là một nghìn."""
    s = fmt_qty(s)
    return s + "0" if re.fullmatch(r"[1-9]\d{0,2},\d{3}", s) else s


def photo_note(item):
    n = len(item["photos"])
    return f"{' ' if item['note'] else ''}({n} ảnh trong phiếu)" if n else ""


def _queue(con, req, people, subject, intro, comment, button):
    cfg = db.settings(con)
    link = f"{cfg.get('base_url', '').rstrip('/')}/phieu/{req['id']}"
    items = get_items(con, req["id"])
    cell = "padding:8px 10px;border:1px solid #b9c4cd;text-align:left;vertical-align:top"
    rows = "".join(
        f"<tr><td style='{cell}'>{escape(i['sap_code'])}</td><td style='{cell}'>{escape(i['name'])}</td>"
        f"<td style='{cell};text-align:right;white-space:nowrap'>{escape(fmt_qty(i['qty']))} {escape(i['unit'])}</td>"
        f"<td style='{cell}'>{escape(i['note'])}{photo_note(i)}</td></tr>" for i in items)
    urgent = "<b style='color:#b3261e'>GẤP</b>, " if req["urgent"] else ""
    where = f"<br>Khu vực: {escape(req['area'])} ({escape(req['hall'])})"
    if req["machine"]:
        where += f"<br>Mã máy: {escape(req['machine'])}"
    note = (f"<p style='margin:0 0 16px;padding:10px 12px;background:#eef2f5'>Ghi chú: {escape(comment)}</p>"
            if comment else "")
    sent = []
    seen = set()
    for p in people:
        addr = p["email"].strip()
        if not addr or addr.lower() in seen:
            continue
        seen.add(addr.lower())
        html = (
            "<div style='font-family:Segoe UI,Arial,sans-serif;font-size:15px;line-height:1.5;color:#16324f;"
            "max-width:680px'>"
            f"<p style='margin:0 0 16px'>Chào {escape(p['full_name'])},</p>"
            f"<p style='margin:0 0 16px'>{intro}</p>{note}"
            f"<p style='margin:0 0 12px'><b>{escape(req['code'])}</b>, {urgent}cần trước {fmt_date(req['needed_by'])}"
            f"<br>Người yêu cầu: {escape(req['requester_name'])}{where}<br>Mục đích: {escape(req['purpose'])}</p>"
            "<table style='border-collapse:collapse;width:100%;font-size:14px;margin:0 0 20px'>"
            f"<tr style='background:#e9edf0'><th style='{cell}'>Mã SAP</th><th style='{cell}'>Tên vật tư</th>"
            f"<th style='{cell};text-align:right'>Số lượng</th><th style='{cell}'>Ghi chú</th></tr>{rows}</table>"
            f"<p style='margin:0 0 16px'><a href='{escape(link)}' style='display:inline-block;background:#16324f;"
            f"color:#ffffff;padding:11px 20px;text-decoration:none;font-weight:600'>{button}</a></p>"
            f"<p style='margin:0;font-size:13px;color:#4c6072'>Nếu nút không mở được, chép địa chỉ này vào trình duyệt: "
            f"{escape(link)}</p></div>")
        t = db.now()
        con.execute(
            "INSERT INTO mails(request_id,to_name,to_addr,subject,html,status,next_try,created_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (req["id"], p["full_name"], addr, " ".join(subject.split()), html,
             "held" if cfg.get("mail_mode", "off") == "off" else "pending", t, t))
        sent.append(p["full_name"])
    return sent


def notify_next(con, req_id, actor, comment=""):
    req = get(con, req_id)
    urgent = "GẤP - " if req["urgent"] else ""
    if req["stage"] == req["first_stage"]:
        intro = f"{escape(actor['full_name'])} vừa gửi phiếu đặt vật tư và đang chờ anh/chị duyệt."
    else:
        intro = (f"{escape(actor['full_name'])} ({label(req['stage'] - 1)}) đã duyệt phiếu đặt vật tư này. "
                 "Phiếu đang chờ anh/chị duyệt tiếp.")
    return _queue(con, req, approvers(con, req["stage"], req["hall"]),
                  f"[Cần duyệt] {urgent}{req['code']} - {req['purpose'][:80]}", intro, comment,
                  "Mở phiếu để duyệt")


def notify_back(con, req_id, actor, src, comment):
    req = get(con, req_id)
    if req["stage"] == 0:
        people = con.execute("SELECT * FROM users WHERE id=? AND active=1", (req["requester_id"],)).fetchall()
        intro = (f"{escape(actor['full_name'])} ({label(src)}) đã trả phiếu về để anh/chị sửa. "
                 "Sửa xong, gửi lại là phiếu tiếp tục được duyệt.")
        button = "Mở phiếu để sửa"
    else:
        # Báo mọi người của cấp đó: người đã duyệt trước đây có thể không trực ca này.
        people = approvers(con, req["stage"], req["hall"])
        intro = (f"{escape(actor['full_name'])} ({label(src)}) đã trả phiếu về cho anh/chị xem lại. "
                 "Anh/chị có thể duyệt lại hoặc trả tiếp về cấp trước.")
        button = "Mở phiếu để xem lại"
    return _queue(con, req, people, f"[Trả về] {req['code']} - {req['purpose'][:80]}", intro, comment, button)


def notify_done(con, req_id, actor, comment):
    req = get(con, req_id)
    people = con.execute("SELECT * FROM users WHERE id=? AND active=1", (req["requester_id"],)).fetchall()
    people += approvers(con, 1, req["hall"])     # nhân viên kho cần biết để đặt hàng
    return _queue(con, req, people, f"[Đã duyệt xong] {req['code']} - {req['purpose'][:80]}",
                  f"Phiếu đặt vật tư này đã được duyệt đủ các cấp. Người duyệt cuối: "
                  f"{escape(actor['full_name'])} ({label(LAST)}).", comment, "Mở phiếu")
