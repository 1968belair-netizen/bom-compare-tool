"""Take the form screenshots used by SOP_BOMCompare.html. Windows only (PrintWindow + Pillow).

    python packaging\\make_screenshots.py <output folder>

The form is filled with FAKE values (synthetic model TST-100-SYN, placeholder user
and paths). Nothing connects to Macola. Called by build.py on every build, so the
pictures always match the current form.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

SHOTS = {
    "01_start_connected.png": "Form at start, green banner: Macola connected",
    "02_not_connected.png": "Red banner: Macola not connected, with the reason",
    "03_search_and_files.png": "Model searched and picked, SAP export chosen",
    "04_done.png": "Comparison finished: Open output folder",
}

FAKE_USER = "DOMAIN\\your.name"
FAKE_DOCS = "C:\\Users\\your.name\\Documents"


def window_image(root):
    """Picture of the form's own client area via PrintWindow on its HWND.

    Only this window is drawn, so nothing behind it can leak into the picture,
    and the size comes from the window itself (no screen coordinates, so display
    scaling can't shift or crop it). Windows only; ctypes, no subprocess.
    """
    import ctypes
    from ctypes import wintypes

    from PIL import Image

    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    hwnd = int(root.wm_frame(), 16)  # Tk's toplevel window (title bar excluded via client area)
    rect = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    w, h = rect.right - rect.left, rect.bottom - rect.top
    hdc = user32.GetDC(hwnd)
    mem = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    old = gdi32.SelectObject(mem, bmp)
    try:
        PW_CLIENTONLY, PW_RENDERFULLCONTENT = 1, 2
        if not user32.PrintWindow(hwnd, mem, PW_CLIENTONLY | PW_RENDERFULLCONTENT):
            raise RuntimeError("PrintWindow failed")

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                        ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                        ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                        ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]

        bih = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        buf = ctypes.create_string_buffer(w * h * 4)
        gdi32.SelectObject(mem, old)
        if gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bih), 0) != h:
            raise RuntimeError("GetDIBits failed")
        img = Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1)
    finally:
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(hwnd, hdc)
    return img, (w, h)


def check_size(img_size, client_size, window_size, needed_size) -> None:
    """The picture must be exactly the window's client area, and the window must fit the whole form."""
    if tuple(img_size) != tuple(client_size):
        raise RuntimeError(f"picture {img_size} is not the window's client area {client_size}")
    if tuple(client_size) != tuple(window_size):
        raise RuntimeError(f"client area {client_size} differs from Tk's window size {window_size} "
                           "(display scaling mismatch)")
    if window_size[0] < needed_size[0] or window_size[1] < needed_size[1]:
        raise RuntimeError(f"window {window_size} is smaller than the form needs {needed_size}: it would be cut off")


def _grab(root, path: Path) -> None:
    root.geometry("")  # back to the form's natural size, so nothing is cut off
    root.update_idletasks()
    root.update()
    root.after(400)
    root.update()
    img, client = window_image(root)
    check_size(img.size, client, (root.winfo_width(), root.winfo_height()),
               (root.winfo_reqwidth(), root.winfo_reqheight()))
    colors = img.convert("RGB").getcolors(maxcolors=1_000_000) or []
    if len(colors) < 20:  # blank or black: the window was not drawn
        raise RuntimeError(f"Screenshot {path.name} looks empty ({img.size}, {len(colors)} colours)")
    img.save(path)
    print(f"{path.name}: {img.size[0]}x{img.size[1]} = window client area, {len(colors)} colours")


def make(out: Path) -> list[Path]:
    import tkinter as tk

    from bom_compare.ui import controller
    from bom_compare.ui.form import BomCompareForm

    out.mkdir(parents=True, exist_ok=True)
    root = tk.Tk()
    root.title("BOMCompare: Macola vs SAP (read-only)")
    root.attributes("-topmost", True)
    form = BomCompareForm(root, check_on_start=False)
    form.out_folder.set(f"{FAKE_DOCS}\\BOM Comparison Output")
    form.as_of.set("2026-12-03")
    form.source.set(controller.SOURCE_LIVE)
    form._on_source_change()
    root.geometry("+40+40")
    files = []
    try:
        form.set_banner(True, f"Connected to Macola (database MACOLA_DB, read-only) as {FAKE_USER}")
        _grab(root, out / "01_start_connected.png")

        form.set_banner(False, "Macola not connected: config.local.ini not found. Copy config.example.ini "
                               "to config.local.ini and fill in the Macola server and database.")
        _grab(root, out / "02_not_connected.png")

        form.set_banner(True, f"Connected to Macola (database MACOLA_DB, read-only) as {FAKE_USER}")
        form.prefix.set("TST")
        form._models = [("TST-100-SYN", "TEST COMPRESSOR 100 (SYNTHETIC)"),
                        ("TST-200-SYN", "TEST COMPRESSOR 200 (SYNTHETIC)"),
                        ("TST-300-SYN", "TEST COMPRESSOR 300 (SYNTHETIC)")]
        form.lb_models.delete(0, "end")
        for n, d in form._models:
            form.lb_models.insert("end", f"{n}   {d}")
        form.lb_models.selection_set(0)
        form.sap_file.set(f"{FAKE_DOCS}\\SAP exports\\TST-100-SYN_BoM_900000100_9999_20261203.xlsx")
        form.status.set("3 model(s) found. Pick one, then Compare.")
        _grab(root, out / "03_search_and_files.png")

        report = f"{FAKE_DOCS}\\BOM Comparison Output\\BOM_compare_TST-100-SYN_20261203_101500.xlsx"
        form.status.set(f"Done. Report: {report}")
        form.b_open.configure(state="normal")
        form._set_details(f"Wrote {report}")
        _grab(root, out / "04_done.png")
        files = [out / name for name in SHOTS]
    finally:
        root.destroy()
    return files


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build" / "sop_images"
    for f in make(target):
        print(f"Wrote {f}")
