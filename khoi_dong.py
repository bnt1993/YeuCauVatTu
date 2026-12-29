"""Điểm bắt đầu của bản .exe: chạy máy chủ, mở cửa sổ phần mềm, giữ biểu tượng ở khay hệ thống.

Tên file có chữ 'ChayThu' thì chạy bản thử. Tham số: --an (tự bật cùng Windows, không mở cửa sổ),
--khong-mo-web (chạy như dịch vụ, không có giao diện)."""
import ctypes
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

WINDOWS = os.name == "nt"
EXE = Path(sys.executable).resolve()
SERVICE = "--khong-mo-web" in sys.argv
HIDDEN = "--an" in sys.argv
QUIET = bool(os.environ.get("VATTU_IM_LANG"))          # kiểm tra tự động: không hiện hộp thoại
TRIAL = "--thu" in sys.argv or "chaythu" in EXE.stem.lower().replace("-", "")
TITLE = "Đặt vật tư - Bản chạy thử" if TRIAL else "Đặt vật tư"
RULE = "DatVatTu"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NO_WINDOW = 0x08000000


def data_dir():
    """Dữ liệu ở chỗ cố định trong hồ sơ người dùng, để chuyển hay thay file .exe không mất dữ liệu."""
    beside = EXE.parent / "data"
    if SERVICE or (not TRIAL and (beside / "vattu.db").exists()):
        return beside
    root = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "DatVatTu"
    return root / ("data-mau" if TRIAL else "data")


DATA = Path(os.environ.setdefault("VATTU_DATA", str(data_dir())))


def ours(port):
    """Cổng này có phải chính phần mềm đặt vật tư đang chạy không?"""
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{port}/dang-chay", timeout=3) as r:
            return r.read(40) == b"dat-vat-tu"
    except (OSError, ValueError):
        return False


def busy(port):
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


def choose_port():
    """8080, hoặc cổng trống kế tiếp nếu phần mềm khác đang dùng. Đã chọn thì giữ nguyên để địa chỉ không đổi."""
    if os.environ.get("VATTU_PORT"):
        return int(os.environ["VATTU_PORT"])
    saved = DATA / "cong.txt"
    if saved.exists():
        return int(saved.read_text().strip())
    options = [8081, 8091, 8092] if TRIAL else [8080, 8090, 8088, 8888]
    port = next((p for p in options if ours(p) or not busy(p)), None)
    if port is None:
        raise RuntimeError(f"Các cổng {', '.join(map(str, options))} đều đang được phần mềm khác dùng.")
    DATA.mkdir(parents=True, exist_ok=True)
    saved.write_text(str(port))
    return port


def message(text, kind=0x40):
    if WINDOWS and not QUIET and not SERVICE:
        ctypes.windll.user32.MessageBoxW(0, text, TITLE, kind | 0x10000)
    else:
        print(text, flush=True)


def run_hidden(*args):
    return subprocess.run(args, capture_output=True, creationflags=NO_WINDOW if WINDOWS else 0, timeout=120)


# ---------- Tường lửa, tự bật cùng Windows ----------

def firewall_ok():
    return run_hidden("netsh", "advfirewall", "firewall", "show", "rule", f"name={RULE}").returncode == 0


def ask_firewall(port):
    """Xin quyền quản trị một lần để mở đúng một cổng cho mạng công ty."""
    message("Windows sẽ hỏi quyền để các máy khác trong công ty mở được phần mềm.\n\nChọn Yes ở cửa sổ sắp hiện.")
    rule = (f"advfirewall firewall add rule name={RULE} dir=in action=allow protocol=TCP "
            f"localport={port} profile=private,domain")
    run_hidden("powershell", "-NoProfile", "-Command",
               f"Start-Process netsh -ArgumentList '{rule}' -Verb RunAs -WindowStyle Hidden -Wait")
    return firewall_ok()


def autostart():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return winreg.QueryValueEx(k, RULE)[0]
    except OSError:
        return ""


def set_autostart(on):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if on:
            winreg.SetValueEx(k, RULE, 0, winreg.REG_SZ, f'"{EXE}" --an')
        elif autostart():
            winreg.DeleteValue(k, RULE)


def first_run(port):
    mark = DATA / "da-cai.txt"
    if not mark.exists():
        set_autostart(True)
        if not firewall_ok():
            ask_firewall(port)
        mark.write_text("Đã cài lần đầu.", "utf-8")
    elif autostart():                    # file .exe được chuyển chỗ: cập nhật đường dẫn
        set_autostart(True)


# ---------- Cửa sổ và khay hệ thống ----------

def edge():
    import winreg
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe") as k:
                path = winreg.QueryValueEx(k, "")[0].strip('"')
                if os.path.exists(path):
                    return path
        except OSError:
            continue
    return None


def open_window(port):
    """Cửa sổ riêng như một ứng dụng; máy không có Edge thì dùng trình duyệt mặc định."""
    url = f"http://localhost:{port}/"
    path = edge() if WINDOWS else None
    if path:
        subprocess.Popen([path, f"--app={url}", "--window-size=1320,880", "--no-first-run"], cwd=os.environ.get("SystemRoot"))
    else:
        webbrowser.open(url)


def show_address(app, port):
    lines = [f"Máy khác mở địa chỉ này bằng trình duyệt:\n\nhttp://{app.server_name()}:{port}",
             f"\nNếu không vào được bằng tên máy, dùng IP:\n\nhttp://{app.lan_ip()}:{port}\n"]
    if not firewall_ok():
        if ask_firewall(port):
            lines.append("Tường lửa: đã mở.")
        else:
            lines.append("Tường lửa: CHƯA mở nên máy khác chưa vào được. Chọn lại mục này và chọn Yes khi Windows hỏi.")
    net = run_hidden("powershell", "-NoProfile", "-Command", "(Get-NetConnectionProfile).NetworkCategory").stdout
    if b"Public" in net:
        lines.append("Mạng đang ở chế độ Public nên máy khác chưa vào được. Mở Settings, Network, đổi sang Private.")
    message("\n".join(lines))


def tray(app, port):
    import pystray
    from PIL import Image
    icon = pystray.Icon("datvattu", Image.open(Path(app.app.static_folder) / "icon.png"), TITLE)

    def leave():
        icon.stop()

    def ready(i):
        i.visible = True
        if not HIDDEN and not (DATA / "da-bao.txt").exists():
            (DATA / "da-bao.txt").write_text("1")
            i.notify("Máy chủ đang chạy. Đóng cửa sổ vẫn không dừng, bấm biểu tượng này để mở lại.", TITLE)

    item = pystray.MenuItem
    menu = [item("Mở phần mềm", lambda: open_window(port), default=True)]
    if not TRIAL:
        menu += [item("Địa chỉ cho máy khác", lambda: threading.Thread(target=show_address, args=(app, port)).start()),
                 item("Tự bật cùng Windows", lambda: set_autostart(not autostart()), checked=lambda _: bool(autostart()))]
    menu += [item("Mở thư mục dữ liệu", lambda: os.startfile(DATA)), pystray.Menu.SEPARATOR,
             item("Dừng máy chủ và thoát", leave)]
    icon.menu = pystray.Menu(*menu)
    icon.run(setup=ready)


# ---------- Chạy ----------

def main():
    if WINDOWS and not SERVICE and EXE.is_relative_to(Path(tempfile.gettempdir()).resolve()):
        raise RuntimeError("Bạn đang mở file ngay trong file nén. Giải nén ra một thư mục cố định, "
                           "ví dụ C:\\DatVatTu, rồi mở lại.")
    if SERVICE:
        os.environ.setdefault("VATTU_PORT", "8081" if TRIAL else "8080")
    if WINDOWS and not SERVICE:                 # mở hai lần cùng lúc: lần sau chờ lần trước chạy xong rồi dùng chung
        handle = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\DatVatTu" + ("Thu" if TRIAL else ""))
        ctypes.windll.kernel32.WaitForSingleObject(handle, 30000)
    port = choose_port()
    os.environ["VATTU_PORT"] = str(port)
    if ours(port):
        if not HIDDEN and not SERVICE:
            open_window(port)
        return
    if busy(port):
        raise RuntimeError(f"Cổng {port} đang được phần mềm khác dùng. Tắt phần mềm đó rồi mở lại.")

    if TRIAL:
        import chay_thu  # noqa: F401  tạo dữ liệu mẫu
    import app
    if not TRIAL:
        app.prepare()
    host = "127.0.0.1" if TRIAL else "0.0.0.0"
    if SERVICE or not WINDOWS:
        app.run(host)
        return
    if not TRIAL and not HIDDEN:
        first_run(port)
    failed = []

    def serve():
        try:
            app.run(host)
        except BaseException as e:              # báo lỗi ở luồng chính
            failed.append(e)

    threading.Thread(target=serve, daemon=True).start()
    for _ in range(120):
        if failed or ours(port):
            break
        time.sleep(0.25)
    if failed or not ours(port):
        raise RuntimeError(f"Máy chủ không khởi động được. {failed[0] if failed else ''}\n\nXem {DATA / 'vattu.log'}")
    ctypes.windll.kernel32.ReleaseMutex(handle)
    if not HIDDEN:
        open_window(port)
    tray(app, port)
    os._exit(0)


if __name__ == "__main__":
    if sys.stdout is None or sys.stderr is None:        # bản không có cửa sổ đen
        sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")
    try:
        main()
    except Exception as e:
        message(f"Phần mềm không chạy được.\n\n{e}", 0x10)
        os._exit(1)
