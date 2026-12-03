"""Take the form screenshots used by SOP_BOMCompare.html. Windows only (Pillow ImageGrab).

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


def _grab(root, path: Path) -> None:
    from PIL import ImageGrab

    root.update_idletasks()
    root.update()
    root.after(400)
    root.update()
    x, y = root.winfo_rootx(), root.winfo_rooty()
    w, h = root.winfo_width(), root.winfo_height()
    img = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)
    colors = img.convert("RGB").getcolors(maxcolors=1_000_000) or []
    if w < 600 or h < 400 or len(colors) < 20:  # a blank or black grab means no visible desktop
        raise RuntimeError(f"Screenshot {path.name} looks empty ({w}x{h}, {len(colors)} colours)")
    img.save(path)
    print(f"{path.name}: {w}x{h}, {len(colors)} colours")


def make(out: Path) -> list[Path]:
    import tkinter as tk

    from bom_compare.ui import controller
    from bom_compare.ui.form import BomCompareForm

    out.mkdir(parents=True, exist_ok=True)
    root = tk.Tk()
    root.title("BOMCompare: Macola vs SAP (read-only)")
    root.geometry("820x700+40+40")
    root.attributes("-topmost", True)
    form = BomCompareForm(root, check_on_start=False)
    form.out_folder.set(f"{FAKE_DOCS}\\BOM Comparison Output")
    form.as_of.set("2026-12-03")
    form.source.set(controller.SOURCE_LIVE)
    form._on_source_change()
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
