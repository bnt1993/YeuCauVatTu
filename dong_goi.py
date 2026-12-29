"""Đóng gói thành .exe trên Windows. Kết quả: dist/DatVatTu."""
import os
import re
import shutil
from pathlib import Path

import PyInstaller.__main__
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
OUT = HERE / "dist" / "DatVatTu"


def icon(path):
    im = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, 255, 255), 40, fill="#16324f")
    for x, color in ((40, "#ffffff"), (104, "#f2b705"), (168, "#6d7f8f")):
        d.rectangle((x, 104, x + 48, 160), fill=color)
    im.save(path, sizes=[(s, s) for s in (16, 32, 48, 64, 128, 256)])


def guide(path):
    """Nhúng định dạng vào hướng dẫn, vì thư mục đóng gói không có thư mục static."""
    css = re.sub(r"@font-face\{.*?\}\n", "", (HERE / "static/app.css").read_text("utf-8"))
    html = (HERE / "HUONG-DAN.html").read_text("utf-8")
    link = '<link rel="stylesheet" href="static/app.css">'
    assert link in html
    path.write_text(html.replace(link, f"<style>{css}</style>"), "utf-8")


if __name__ == "__main__":
    os.chdir(HERE)
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    (HERE / "build").mkdir(exist_ok=True)
    icon(HERE / "build/icon.ico")
    PyInstaller.__main__.run([
        "khoi_dong.py", "--onefile", "--console", "--noconfirm", "--clean", "--name", "DatVatTu",
        "--icon", str(HERE / "build/icon.ico"), "--distpath", str(OUT), "--specpath", "build", "--workpath", "build",
        "--exclude-module", "numpy", "--exclude-module", "tkinter",
        "--add-data", f"{HERE / 'templates'}{os.pathsep}templates", "--add-data", f"{HERE / 'static'}{os.pathsep}static"])
    exe = next(OUT.glob("DatVatTu*"))
    shutil.copy2(exe, exe.with_name("DatVatTu-ChayThu" + exe.suffix))
    for name in ("TU-CHAY-CUNG-MAY-CHU.bat", "TAT-TU-CHAY.bat", "may-chu.ps1"):
        shutil.copy2(HERE / name, OUT / name)
    guide(OUT / "HUONG-DAN.html")
