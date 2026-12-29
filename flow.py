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
CREATORS = ("requester", "warehouse")     # các vai trò được lập phiếu


# Các trường của một dòng trên phiếu, đúng thứ tự hiển thị, trong file mẫu và file xuất.
LINE = [("day", "Date"), ("area", "Area"), ("sap_code", "SAP"), ("name", "Description"), ("part_no", "Part No"),
        ("supplier", "Supplier"), ("qty", "Qty need to order"), ("order_type", "Order type"),
        ("reorder", "Reorder point"), ("min_lot", "Min lot size"), ("unit", "Unit"), ("note", "Note")]
LABELS = dict(LINE)


class FlowError(Exception):
    """Lỗi có câu giải thích để hiện cho người dùng."""


def label(stage):
    return STAGES[stage][1] if stage <= LAST else "Hoàn tất"


def hall_list(user):
    return [h for h in user["halls"].split("|") if h]


def halls_text(halls, total):
    """'|Hall 1|' -> 'Hall 1'; để trống là mọi hall."""
    if not halls:
        return "Cả 2 hall" if total == 2 else "Mọi hall"
    return ", ".join(h for h in halls.split("|") if h)


def covers(user, hall):
    """Người này có phụ trách hall đó không? Để trống là mọi hall."""
    return not user["halls"] or f"|{hall}|" in user["halls"]


# ---------- Duyệt thay ----------

CAN_DELEGATE = ("sup", "head_hall", "head_maint")   # người nhờ và người thay đều thuộc các vai trò này
DELEGATION_ON = "d.cancelled=0 AND d.start_day<=? AND d.end_day>=?"


def today2():
    return [db.now()[:10]] * 2


def with_hats(con, user):
    """Thêm các vai người này đang giữ hôm nay: vai của mình và vai được nhờ duyệt thay."""
    u = dict(user)
    u["hats"] = [{"role": u["role"], "halls": u["halls"], "for_name": ""}]
    if u["role"] in CAN_DELEGATE:
        u["hats"] += [dict(r) for r in con.execute(
            f"SELECT f.role, f.halls, f.full_name AS for_name FROM delegations d JOIN users f ON f.id=d.from_id "
            f"WHERE d.to_id=? AND f.active=1 AND {DELEGATION_ON}", [u["id"]] + today2()) if r["role"] in CAN_DELEGATE]
    return u


def hats(user):
    try:
        return user["hats"]
    except (KeyError, IndexError):
        return [{"role": user["role"], "halls": user["halls"], "for_name": ""}]


def hat_for(user, req):
    """Vai dùng để duyệt phiếu này; vai của chính mình được ưu tiên."""
    return next((h for h in hats(user) if STAGE_OF.get(h["role"], 0) == req["stage"] and covers(h, req["hall"])), None)


def _people(con, stage, hall):
    """Từng người giữ cấp này, kèm những người đang duyệt thay họ."""
    people = con.execute("SELECT * FROM users WHERE active=1 AND role=? ORDER BY full_name",
                         (STAGES[stage][0],)).fetchall()
    return [(dict(p, for_name=""), [dict(r) for r in con.execute(
        f"SELECT t.*, ? AS for_name FROM delegations d JOIN users t ON t.id=d.to_id WHERE d.from_id=? AND t.active=1 "
        f"AND {DELEGATION_ON}", [p["full_name"], p["id"]] + today2()) if r["role"] in CAN_DELEGATE])
        for p in people if covers(p, hall)]


def _unique(people):
    seen = {}
    for p in people:
        seen.setdefault(p["id"], p)
    return list(seen.values())


def approvers(con, stage, hall):
    """Mọi người có quyền duyệt cấp này. Hai Sup hai ca đều nằm trong danh sách, ai đang trực thì duyệt."""
    pairs = _people(con, stage, hall)
    return _unique([p for p, _ in pairs] + [t for _, ts in pairs for t in ts])


def receivers(con, stage, hall):
    """Người nhận mail: ai đang nhờ duyệt thay thì mail chuyển cho người thay."""
    return _unique([x for p, ts in _people(con, stage, hall) for x in (ts or [p])])


def names(people):
    return ", ".join(p["full_name"] + (f" (thay {p['for_name']})" if p["for_name"] else "") for p in people)


def require_approver(con, stage, hall):
    people = approvers(con, stage, hall)
    if not people:
        raise FlowError(f"Chưa có tài khoản {label(stage)} cho {hall}. "
                        "Báo quản trị thêm tài khoản rồi thử lại.")
    return people


def can_act(user, req):
    """Người này có đang giữ quyền duyệt phiếu không?"""
    return (req["status"] == "open" and req["stage"] >= 1
            and hat_for(user, req) is not None)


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
    return any(STAGE_OF.get(h["role"], 0) >= 1 and covers(h, req["hall"]) for h in hats(user))


def _hat_sql(hat):
    mine = hall_list(hat)
    return (f"r.hall IN ({','.join('?' * len(mine))})", mine) if mine else ("1=1", [])


def scope_sql(user):
    """Điều kiện SQL tương ứng với can_view."""
    if user["is_admin"]:
        return "1=1", []
    sql, args = ["r.requester_id=?"], [user["id"]]
    for h in hats(user):
        if STAGE_OF.get(h["role"], 0) >= 1:
            part, more = _hat_sql(h)
            sql.append(part)
            args += more
    return "(" + " OR ".join(sql) + ")", args


def mine_sql(user):
    """Điều kiện SQL cho các phiếu đang chờ chính người này: duyệt, hoặc sửa phiếu của mình."""
    sql, args = ["(r.stage=0 AND r.requester_id=?)"], [user["id"]]
    for h in hats(user):
        if STAGE_OF.get(h["role"], 0) >= 1:
            part, more = _hat_sql(h)
            sql.append(f"(r.stage=? AND {part})")
            args += [STAGE_OF[h["role"]]] + more
    return "r.status='open' AND (" + " OR ".join(sql) + ")", args


# ---------- Theo dõi sau khi duyệt xong ----------

TRACK = {"": "Chờ đặt hàng", "ordered": "Đã đặt hàng", "arrived": "Hàng đã về", "delivered": "Đã giao",
         "dropped": "Không đặt"}
FINAL = ("delivered", "dropped")
NOT_FINISHED = "EXISTS(SELECT 1 FROM items x WHERE x.request_id=r.id AND x.state NOT IN ('delivered','dropped'))"
TO_ORDER = "EXISTS(SELECT 1 FROM items x WHERE x.request_id=r.id AND x.state='')"


def can_track(user, req):
    return req["status"] == "done" and ((user["role"] == "warehouse" and covers(user, req["hall"])) or bool(user["is_admin"]))


def track_label(states):
    """Tình trạng chung của phiếu là tình trạng của dòng chậm nhất."""
    left = [x for x in states if x not in FINAL]
    if not left:
        return "Không đặt" if all(x == "dropped" for x in states) else "Đã giao đủ"
    slow = min(left, key=list(TRACK).index)
    n = sum(x == slow for x in states)
    return TRACK[slow] + (f" {n}/{len(states)} dòng" if n < len(states) else "")


def track(con, user, req_id, version, item_ids, state, po, eta, comment):
    if state not in TRACK or not state:
        raise FlowError("Chọn tình trạng mới.")
    if not item_ids:
        raise FlowError("Chọn ít nhất một dòng vật tư.")
    if state == "dropped" and not comment:
        raise FlowError("Ghi lý do không đặt để người yêu cầu biết.")
    with db.write(con):
        req = get(con, req_id)
        if not can_track(user, req) or req["version"] != version:
            raise FlowError("Phiếu này vừa được cập nhật ở nơi khác. Đây là trạng thái mới nhất.")
        items = [i for i in get_items(con, req_id) if i["id"] in item_ids]
        if len(items) != len(set(item_ids)):
            raise FlowError("Chọn lại dòng vật tư.")
        for i in items:
            con.execute("UPDATE items SET state=?, po=?, eta=? WHERE id=?",
                        (state, po or i["po"], eta or i["eta"], i["id"]))
        con.execute("UPDATE requests SET version=version+1 WHERE id=?", (req_id,))
        text = f"{TRACK[state]}: {', '.join(i['sap_code'] for i in items)}"
        if po:
            text += f". PR/PO {po}"
        if eta and state == "ordered":
            text += f". Dự kiến về {fmt_date(eta)}"
        if comment:
            text += f". {comment}"
        _event(con, req_id, user, "track", req["stage"], req["stage"], text)
        if state == "delivered":            # người yêu cầu vừa nhận tận tay, không cần mail
            return []
        people = con.execute("SELECT * FROM users WHERE id=? AND active=1", (req["requester_id"],)).fetchall()
        return _queue(con, get(con, req_id), people, f"[{TRACK[state]}] {req['code']} - {req['purpose'][:80]}",
                      f"{escape(user['full_name'])} (kho) vừa cập nhật phiếu đặt vật tư của anh/chị.", text, "Mở phiếu")


def _event(con, req_id, user, action, src, dst, comment="", for_name=""):
    con.execute("INSERT INTO events(request_id,user_id,user_name,action,from_stage,to_stage,comment,at,for_name) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (req_id, user["id"], user["full_name"], action, src, dst, comment, db.now(), for_name))


def _items(con, req_id, items):
    """Ghi lại các dòng vật tư kèm ảnh. Trả về tên file ảnh không còn dùng để xóa sau."""
    con.execute("UPDATE photos SET item_id=NULL WHERE request_id=?", (req_id,))
    con.execute("DELETE FROM items WHERE request_id=?", (req_id,))
    for pos, x in enumerate(items, 1):
        item_id = con.execute(
            f"INSERT INTO items(request_id,pos,{','.join(LABELS)}) VALUES(?,?{',?' * len(LINE)})",
            [req_id, pos] + [x.get(k, "") for k in LABELS]).lastrowid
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


def title(items):
    """Tên phiếu lấy từ các dòng vật tư."""
    more = len(items) - 1
    return items[0]["name"][:120] + (f" và {more} vật tư khác" if more else "")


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


def show(key, value):
    if key == "day":
        return fmt_date(value)
    return fmt_qty(value) if key in ("qty", "reorder", "min_lot") else value


def _changes(old_req, old_items, head, items):
    """Tóm tắt người yêu cầu đã sửa gì, để cấp duyệt khỏi phải dò lại."""
    out = []
    if bool(old_req["urgent"]) != bool(head["urgent"]):
        out.append("chuyển thành gấp" if head["urgent"] else "bỏ gấp")
    a = {(x["sap_code"], x["area"]): x for x in old_items}
    b = {(x["sap_code"], x["area"]): x for x in items}
    out += [f"bỏ {k[0]}" for k in a if k not in b]
    for k, x in b.items():
        code = k[0]
        if k not in a:
            out.append(f"thêm {code} ({fmt_qty(x['qty'])} {x['unit']})")
            continue
        y = a[k]
        if (y["qty"], y["unit"]) != (x["qty"], x["unit"]):
            out.append(f"{code}: {fmt_qty(y['qty'])} {y['unit']} → {fmt_qty(x['qty'])} {x['unit']}")
        for f, label_ in LINE:
            if f not in ("sap_code", "area", "qty", "unit") and y[f] != x.get(f, ""):
                out.append(f"{code}: {label_} {show(f, y[f]) or 'trống'} → {show(f, x.get(f, '')) or 'trống'}")
        if x["new_photos"]:
            out.append(f"{code}: thêm {len(x['new_photos'])} ảnh")
        gone = len(set(y["photos"]) - set(x["keep"]))
        if gone:
            out.append(f"{code}: bỏ {gone} ảnh")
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
        src, acting = req["stage"], hat_for(user, req)["for_name"]
        if src == LAST:
            _move(con, req, LAST + 1, "done")
            _event(con, req_id, user, "approve", src, LAST + 1, comment, acting)
            return notify_done(con, req_id, user, comment)
        require_approver(con, src + 1, req["hall"])
        _move(con, req, src + 1)
        _event(con, req_id, user, "approve", src, src + 1, comment, acting)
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
        _event(con, req_id, user, "return", src, dst, comment, hat_for(user, req)["for_name"])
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


def part_note(item):
    parts = [f"{LABELS[k]}: {escape(item[k])}" for k in ("part_no", "supplier") if item[k]]
    return f"<br><span style='color:#4c6072;font-size:13px'>{', '.join(parts)}</span>" if parts else ""


def photo_note(item):
    n = len(item["photos"])
    return f"{' ' if item['note'] else ''}({n} ảnh trong phiếu)" if n else ""


def _queue(con, req, people, subject, intro, comment, button):
    cfg = db.settings(con)
    link = f"{cfg.get('base_url', '').rstrip('/')}/phieu/{req['id']}"
    items = get_items(con, req["id"])
    cell = "padding:8px 10px;border:1px solid #b9c4cd;text-align:left;vertical-align:top"
    rows = "".join(
        f"<tr><td style='{cell}'>{escape(i['sap_code'])}</td><td style='{cell}'>{escape(i['name'])}{part_note(i)}</td>"
        f"<td style='{cell};text-align:right;white-space:nowrap'>{escape(fmt_qty(i['qty']))} {escape(i['unit'])}</td>"
        f"<td style='{cell}'>{escape(i['area'])}</td>"
        f"<td style='{cell}'>{escape(i['note'])}{photo_note(i)}</td></tr>" for i in items)
    urgent = "<b style='color:#b3261e'>GẤP</b>, " if req["urgent"] else ""
    where = f"<br>Area: {escape(req['area'])} ({escape(req['hall'])})"
    if req["machine"]:
        where += f"<br>Mã máy: {escape(req['machine'])}"
    note = (f"<p style='margin:0 0 16px;padding:10px 12px;background:#eef2f5'>Ghi chú: {escape(comment)}</p>"
            if comment else "")
    sent = []
    seen = set()
    for p in map(dict, people):
        addr = p["email"].strip()
        if not addr or addr.lower() in seen:
            continue
        seen.add(addr.lower())
        html = (
            "<div style='font-family:Segoe UI,Arial,sans-serif;font-size:15px;line-height:1.5;color:#16324f;"
            "max-width:680px'>"
            f"<p style='margin:0 0 16px'>Chào {escape(p['full_name'])},</p>"
            f"<p style='margin:0 0 16px'>{intro}"
            + (f" Anh/chị đang duyệt thay {escape(p['for_name'])}." if p.get("for_name") else "") + f"</p>{note}"
            f"<p style='margin:0 0 12px'><b>{escape(req['code'])}</b>, {urgent}tạo ngày {fmt_date(req['created_at'])}"
            f"<br>Người yêu cầu: {escape(req['requester_name'])}{where}</p>"
            "<table style='border-collapse:collapse;width:100%;font-size:14px;margin:0 0 20px'>"
            f"<tr style='background:#e9edf0'><th style='{cell}'>SAP</th><th style='{cell}'>Description</th>"
            f"<th style='{cell};text-align:right'>Qty need to order</th><th style='{cell}'>Area</th>"
            f"<th style='{cell}'>Note</th></tr>{rows}</table>"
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
        sent.append(p["full_name"] + (f" (thay {p['for_name']})" if p.get("for_name") else ""))
    return sent


def notify_next(con, req_id, actor, comment=""):
    req = get(con, req_id)
    urgent = "GẤP - " if req["urgent"] else ""
    if req["stage"] == req["first_stage"]:
        intro = f"{escape(actor['full_name'])} vừa gửi phiếu đặt vật tư và đang chờ anh/chị duyệt."
    else:
        intro = (f"{escape(actor['full_name'])} ({label(req['stage'] - 1)}) đã duyệt phiếu đặt vật tư này. "
                 "Phiếu đang chờ anh/chị duyệt tiếp.")
    return _queue(con, req, receivers(con, req["stage"], req["hall"]),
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
        people = receivers(con, req["stage"], req["hall"])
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
