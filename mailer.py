"""Gửi mail: Microsoft Graph (khuyên dùng với Microsoft 365) hoặc SMTP."""
import json
import logging
import os
import re
import smtplib
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr

import db

LOGIN_URL = os.environ.get("VATTU_LOGIN_URL", "https://login.microsoftonline.com")
GRAPH_URL = os.environ.get("VATTU_GRAPH_URL", "https://graph.microsoft.com")
RETRY_MINUTES = [1, 5, 15, 60, 180]      # sau 6 lần lỗi thì dừng, quản trị bấm gửi lại
log = logging.getLogger("vattu.mail")
wake = threading.Event()
_token = {}


class MailError(Exception):
    pass


def _post(url, body, headers):
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8", "replace")
        raise MailError(explain(e.code, text)) from None
    except OSError as e:
        raise MailError(f"Không kết nối được tới Microsoft: {getattr(e, 'reason', e)}") from None


def explain(code, text):
    """Đổi các lỗi hay gặp thành hướng xử lý."""
    hints = [
        ("AADSTS7000215", "Client secret sai. Chép cột Value của secret, không phải Secret ID."),
        ("AADSTS7000222", "Client secret đã hết hạn. Tạo secret mới trong Entra."),
        ("AADSTS700016", "Không tìm thấy ứng dụng. Kiểm tra Client ID và Tenant ID."),
        ("AADSTS90002", "Tenant ID sai."),
        ("AADSTS900023", "Tenant ID sai."),
        ("ErrorAccessDenied", "Ứng dụng chưa có quyền Mail.Send (loại Application) đã được admin consent, "
                              "hoặc bị giới hạn không cho gửi từ hộp thư này."),
        ("ErrorInvalidUser", "Hộp thư gửi không tồn tại."),
        ("ResourceNotFound", "Hộp thư gửi không tồn tại hoặc chưa có giấy phép Exchange Online."),
        ("MailboxNotEnabledForRESTAPI", "Hộp thư gửi chưa có giấy phép Exchange Online."),
    ]
    for key, msg in hints:
        if key in text:
            return f"{msg} (mã {key})"
    m = re.search(r'"(?:message|error_description)"\s*:\s*"([^"]{1,250})', text)
    return f"Microsoft báo lỗi {code}: {m.group(1) if m else text[:200]}"


def _graph(cfg, to_name, to_addr, subject, html):
    key = (cfg.get("graph_tenant"), cfg.get("graph_client"), cfg.get("graph_secret"))
    if not all(key) or not cfg.get("mail_from"):
        raise MailError("Chưa điền đủ Tenant ID, Client ID, Client secret và hộp thư gửi.")
    if _token.get("key") != key or _token.get("exp", 0) < time.time():
        raw = _post(f"{LOGIN_URL}/{urllib.parse.quote(key[0], safe='')}/oauth2/v2.0/token",
                    urllib.parse.urlencode({
                        "client_id": key[1], "client_secret": key[2], "grant_type": "client_credentials",
                        "scope": "https://graph.microsoft.com/.default"}).encode(),
                    {"Content-Type": "application/x-www-form-urlencoded"})
        data = json.loads(raw)
        _token.update(key=key, value=data["access_token"], exp=time.time() + int(data["expires_in"]) - 120)
    body = {"message": {
        "subject": subject, "body": {"contentType": "HTML", "content": html},
        "toRecipients": [{"emailAddress": {"address": to_addr, "name": to_name}}]},
        "saveToSentItems": True}
    try:
        _post(f"{GRAPH_URL}/v1.0/users/{urllib.parse.quote(cfg['mail_from'], safe='@')}/sendMail",
              json.dumps(body).encode(),
              {"Content-Type": "application/json", "Authorization": f"Bearer {_token['value']}"})
    except MailError:
        _token.clear()          # quyền có thể vừa được cấp: lần sau lấy token mới
        raise


def _smtp(cfg, to_name, to_addr, subject, html):
    if not cfg.get("smtp_host") or not cfg.get("mail_from"):
        raise MailError("Chưa điền máy chủ SMTP hoặc hộp thư gửi.")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr(("Đặt vật tư", cfg["mail_from"]))
    msg["To"] = formataddr((" ".join(to_name.split()), to_addr))
    msg.set_content("Mở mail này ở chế độ HTML để xem phiếu đặt vật tư.")
    msg.add_alternative(html, subtype="html")
    host, port, sec = cfg["smtp_host"], int(cfg.get("smtp_port") or 587), cfg.get("smtp_security", "starttls")
    ctx = ssl.create_default_context()
    try:
        conn = (smtplib.SMTP_SSL(host, port, timeout=20, context=ctx) if sec == "ssl"
                else smtplib.SMTP(host, port, timeout=20))
        with conn as s:
            if sec == "starttls":
                s.starttls(context=ctx)
            if cfg.get("smtp_user"):
                s.login(cfg["smtp_user"], cfg.get("smtp_pass", ""))
            s.send_message(msg)
    except smtplib.SMTPAuthenticationError as e:
        text = e.smtp_error.decode("utf-8", "replace") if isinstance(e.smtp_error, bytes) else str(e.smtp_error)
        extra = (" Microsoft 365 đã tắt mặc định kiểu đăng nhập SMTP bằng mật khẩu; nên chuyển sang cách "
                 "Microsoft Graph." if "5.7." in text else "")
        raise MailError(f"Máy chủ mail không nhận tài khoản hoặc mật khẩu.{extra} ({text[:160]})") from None
    except (smtplib.SMTPException, OSError) as e:
        raise MailError(f"Không gửi được qua SMTP: {e}") from None


def deliver(cfg, to_name, to_addr, subject, html):
    mode = cfg.get("mail_mode", "off")
    if mode == "graph":
        _graph(cfg, to_name, to_addr, subject, html)
    elif mode == "smtp":
        _smtp(cfg, to_name, to_addr, subject, html)
    else:
        raise MailError("Chưa bật gửi mail.")


def run_once(con):
    """Gửi mọi mail đến hạn. Trả về số mail đã xử lý."""
    cfg = db.settings(con)
    if cfg.get("mail_mode", "off") == "off":
        return 0
    rows = con.execute("SELECT * FROM mails WHERE status='pending' AND next_try<=? ORDER BY id LIMIT 50",
                       (db.now(),)).fetchall()
    for m in rows:
        try:
            deliver(cfg, m["to_name"], m["to_addr"], m["subject"], m["html"])
        except Exception as e:      # một mail hỏng không được làm dừng các mail khác
            if not isinstance(e, MailError):
                log.exception("Lỗi gửi mail %s", m["id"])
            n = m["attempts"]
            if n < len(RETRY_MINUTES):
                nxt = (datetime.now(db.VN) + timedelta(minutes=RETRY_MINUTES[n])).strftime("%Y-%m-%d %H:%M:%S")
                con.execute("UPDATE mails SET attempts=attempts+1, next_try=?, error=? WHERE id=?",
                            (nxt, str(e), m["id"]))
            else:
                con.execute("UPDATE mails SET attempts=attempts+1, status='failed', error=? WHERE id=?",
                            (str(e), m["id"]))
        else:
            con.execute("UPDATE mails SET status='sent', attempts=attempts+1, error='', sent_at=? WHERE id=?",
                        (db.now(), m["id"]))
    return len(rows)


def worker():
    while True:
        wake.clear()
        try:
            con = db.connect()
            try:
                run_once(con)
            finally:
                con.close()
            db.daily_backup()
        except Exception:
            log.exception("Lỗi ở luồng gửi mail")
        wake.wait(20)


def start():
    threading.Thread(target=worker, daemon=True, name="mail").start()
