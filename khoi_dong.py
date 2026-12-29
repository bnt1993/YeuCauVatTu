"""Điểm bắt đầu của bản .exe. Tên file có chữ 'thu' (DatVatTu-ChayThu.exe) thì chạy bản thử."""
import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

SERVICE = "--khong-mo-web" in sys.argv          # chạy nền trên máy chủ: không mở trình duyệt, không chờ bấm phím
TRIAL = "--thu" in sys.argv or "chaythu" in Path(sys.executable).stem.lower().replace("-", "")
PORT = int(os.environ.setdefault("VATTU_PORT", "8081" if TRIAL else "8080"))


def is_open():
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def open_browser():
    for _ in range(120):
        if is_open():
            webbrowser.open(f"http://localhost:{PORT}")
            return
        time.sleep(0.5)


def main():
    for stream in (sys.stdout, sys.stderr):
        if stream:
            stream.reconfigure(errors="replace")
    if not SERVICE and is_open():                # bấm đúp lần hai: mở lại trang đang chạy
        print("Phan mem dang chay san, dang mo trinh duyet...")
        webbrowser.open(f"http://localhost:{PORT}")
        time.sleep(3)
        return
    print("Dang khoi dong, doi vai giay...", flush=True)
    if not SERVICE:
        threading.Thread(target=open_browser, daemon=True).start()
    if TRIAL:
        import chay_thu  # noqa: F401
    else:
        import app
        app.prepare()
        app.run()


if __name__ == "__main__":
    try:
        main()
    except (Exception, SystemExit) as e:
        if isinstance(e, SystemExit) and not e.code:
            raise
        print(f"\nPhan mem khong chay duoc: {e}")
        if not SERVICE:
            input("Chup man hinh nay gui nguoi ho tro. Nhan Enter de dong.")
        sys.exit(1)
