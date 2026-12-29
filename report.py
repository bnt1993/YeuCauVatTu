"""Số liệu báo cáo: vật tư, máy, khu vực, thời gian chờ ở từng cấp."""
from datetime import datetime

import flow


def build(con, user, start, end, hall="", limit=20):
    """Tính trên các phiếu tạo trong khoảng ngày, trong phạm vi người xem được phép thấy."""
    where, args = flow.scope_sql(user)
    where += " AND r.created_at>=? AND r.created_at<=?"
    args = args + [start, end + " 23:59:59"]
    if hall:
        where += " AND r.hall=?"
        args.append(hall)
    used = f"{where} AND r.status='done' AND i.state<>'dropped'"

    def q(sql, more=()):
        return [dict(r) for r in con.execute(sql, args + list(more))]

    out = {
        "status": q(f"""SELECT COUNT(*) AS total, COALESCE(SUM(r.status='open'),0) AS open,
            COALESCE(SUM(r.status='done'),0) AS done, COALESCE(SUM(r.status='cancelled'),0) AS cancelled
            FROM requests r WHERE {where}""")[0],
        "materials": q(f"""SELECT i.sap_code AS code, MAX(i.name) AS name, i.unit, SUM(CAST(i.qty AS REAL)) AS qty,
            COUNT(DISTINCT r.id) AS n FROM requests r JOIN items i ON i.request_id=r.id WHERE {used}
            GROUP BY i.sap_code, i.unit ORDER BY n DESC, qty DESC, code LIMIT ?""", [limit]),
        "machines": q(f"""SELECT r.machine AS name, r.area, COUNT(DISTINCT r.id) AS n, COUNT(*) AS lines
            FROM requests r JOIN items i ON i.request_id=r.id WHERE {used} AND r.machine<>''
            GROUP BY UPPER(r.machine), r.area ORDER BY n DESC, lines DESC, name LIMIT ?""", [limit]),
        "suppliers": q(f"""SELECT i.supplier AS name, COUNT(DISTINCT r.id) AS n, COUNT(*) AS lines
            FROM requests r JOIN items i ON i.request_id=r.id WHERE {used} AND i.supplier<>''
            GROUP BY UPPER(i.supplier) ORDER BY n DESC, lines DESC, name LIMIT ?""", [limit]),
        "areas": q(f"""SELECT i.area AS name, r.hall, COUNT(DISTINCT r.id) AS n,
            COUNT(DISTINCT CASE WHEN r.urgent=1 THEN r.id END) AS urgent
            FROM requests r JOIN items i ON i.request_id=r.id WHERE {where} GROUP BY r.hall, i.area ORDER BY n DESC"""),
        "months": q(f"""SELECT substr(r.created_at,1,7) AS name, COUNT(*) AS n
            FROM requests r WHERE {where} GROUP BY 1 ORDER BY 1"""),
    }
    # Thời gian chờ ở một cấp: từ lúc phiếu tới cấp đó đến lúc cấp đó duyệt hoặc trả về.
    waits = {s: [] for s in range(1, flow.LAST + 1)}
    returned = dict.fromkeys(waits, 0)
    before = {}
    for e in con.execute(f"""SELECT e.request_id, e.action, e.from_stage, e.at FROM events e
            JOIN requests r ON r.id=e.request_id WHERE {where} AND e.action IN ('submit','approve','return')
            ORDER BY e.request_id, e.id""", args):
        t = datetime.fromisoformat(e["at"])
        s = e["from_stage"]
        if s in waits and e["request_id"] in before:
            waits[s].append((t - before[e["request_id"]]).total_seconds() / 3600)
            returned[s] += e["action"] == "return"
        before[e["request_id"]] = t
    out["stages"] = [{"name": flow.label(s), "n": len(w), "avg": sum(w) / len(w) if w else None,
                      "max": max(w) if w else None, "returned": returned[s]} for s, w in waits.items()]
    return out


def duration(h):
    """3.5 giờ -> '3 giờ 30 phút'."""
    if h is None:
        return "chưa có"
    m = round(h * 60)
    if m < 60:
        return f"{m} phút"
    if m < 48 * 60:
        return f"{m // 60} giờ" + (f" {m % 60} phút" if m % 60 else "")
    return f"{m / 1440:.1f} ngày".replace(".", ",")
