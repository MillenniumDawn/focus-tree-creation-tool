"""Temporary: what Tk says about screens, frames and maximized windows here."""

import os
import subprocess
import sys
import time
import tkinter as tk


def work_area(rect):
    import ctypes
    from ctypes import wintypes

    class MonitorInfo(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    user32 = ctypes.windll.user32
    user32.MonitorFromRect.restype = wintypes.HMONITOR
    info = MonitorInfo(cbSize=ctypes.sizeof(MonitorInfo))
    monitor = user32.MonitorFromRect(ctypes.byref(wintypes.RECT(*rect)), 2)
    ok = user32.GetMonitorInfoW(wintypes.HMONITOR(monitor), ctypes.byref(info))
    m, w = info.rcMonitor, info.rcWork
    return ok, (m.left, m.top, m.right, m.bottom), (w.left, w.top, w.right, w.bottom)


def outer(root):
    if sys.platform != "win32":
        return ""
    import ctypes
    from ctypes import wintypes

    rect = wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(int(root.wm_frame(), 16), ctypes.byref(rect))
    return (rect.left, rect.top, rect.right, rect.bottom)


def pump(root, seconds=0.6):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        root.update()
        time.sleep(0.02)


def show(root, what):
    pump(root)
    print(
        f"{what:34} geometry {root.geometry():22} client",
        (root.winfo_rootx(), root.winfo_rooty(), root.winfo_width(), root.winfo_height()),
        "outer", outer(root), "state", root.state(),
        "zoomed", zoomed(root), flush=True,
    )


def zoomed(root):
    if root.tk.call("tk", "windowingsystem") == "x11":
        return root.attributes("-zoomed")
    return root.state() == "zoomed"


def zoom(root, on=True):
    if root.tk.call("tk", "windowingsystem") == "x11":
        root.attributes("-zoomed", on)
    else:
        root.state("zoomed" if on else "normal")


def shot(name):
    folder = os.environ.get("SHOTS")
    if not folder:
        return
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{sys.platform}_{name}.png")
    if sys.platform == "darwin":
        subprocess.run(["screencapture", "-x", path], check=False, timeout=20)
    elif sys.platform == "win32":
        from PIL import ImageGrab

        ImageGrab.grab(all_screens=True).save(path)


if sys.platform == "win32" and "--no-dpi" not in sys.argv:
    import ctypes

    print("dpi", ctypes.windll.shcore.SetProcessDpiAwareness(2))
root = tk.Tk()
print(sys.platform, "tk", root.tk.call("info", "patchlevel"), "scaling", root.tk.call("tk", "scaling"))
print("screen", root.winfo_screenwidth(), root.winfo_screenheight(), "vroot", root.winfo_vrootx(), root.winfo_vrooty(), root.winfo_vrootwidth(), root.winfo_vrootheight(), "maxsize before", root.maxsize())
if sys.platform == "win32":
    print("work area", work_area((0, 0, 100, 100)), "far away", work_area((5000, 5000, 6000, 6000)))
    metrics = {n: ctypes.windll.user32.GetSystemMetrics(i) for n, i in dict(CXSCREEN=0, CYSCREEN=1, CYCAPTION=4, CXFRAME=32, CYFRAME=33, CXPADDED=92, CXMAXIMIZED=61, CYMAXIMIZED=62, XV=76, YV=77, CXV=78, CYV=79).items()}
    print("metrics", metrics)
root.configure(bg="white")
tk.Label(root, text="top left", bg="yellow").place(x=0, y=0)
tk.Label(root, text="bottom right", bg="yellow").place(relx=1, rely=1, anchor="se")
show(root, "as it opens")
print("maxsize mapped", root.maxsize())
screen = (root.winfo_screenwidth(), root.winfo_screenheight())
for g in ("800x600", "800x600+0+0", "700x500+100+80", "1440x880+-37+-56", "%dx%d+0+0" % root.maxsize(), "600x400+-300+-200", "600x400+5000+4000", "600x400+300+300"):
    root.geometry(g)
    show(root, g)
    if g.endswith("+0+0") or g.startswith("1440"):
        shot(g.replace("+", "_"))
zoom(root)
show(root, "maximized")
shot("zoomed")
zoom(root, False)
show(root, "and back")
root.iconify()
show(root, "iconified")
root.deiconify()
show(root, "and back")
if sys.platform == "darwin":
    root.attributes("-fullscreen", True)
    pump(root, 3)
    show(root, "full screen")
    root.attributes("-fullscreen", False)
    pump(root, 3)
    show(root, "and back")
root.destroy()

root = tk.Tk()
root.geometry("640x420+50+60")
root.update_idletasks()
zoom(root)
show(root, "640x420+50+60, starts maximized")
zoom(root, False)
show(root, "and back")
root.destroy()


def displays():
    """All monitors of a Mac, from CoreGraphics: x, y, width, height."""
    import ctypes

    class Rect(ctypes.Structure):
        _fields_ = [(name, ctypes.c_double) for name in ("x", "y", "width", "height")]

    graphics = ctypes.CDLL(
        "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
    )
    graphics.CGDisplayBounds.restype = Rect
    graphics.CGDisplayBounds.argtypes = [ctypes.c_uint32]
    ids, count = (ctypes.c_uint32 * 16)(), ctypes.c_uint32()
    error = graphics.CGGetActiveDisplayList(16, ids, ctypes.byref(count))
    found = [graphics.CGDisplayBounds(number) for number in ids[: count.value]]
    return error, [(r.x, r.y, r.width, r.height) for r in found]


if sys.platform == "darwin":
    print("displays", displays())
for g in (
    "600x400+5000+4000",
    "600x400+-3000+-2000",
    "600x400+100+700",
    "3000x2000+0+0",
    "1440x880+-37+-56",
    "%dx%d" % (screen[0], screen[1]),
):
    root = tk.Tk()
    first = root.maxsize()
    root.geometry(g)
    root.update_idletasks()
    show(root, "starts with " + g)
    print("   maxsize before", first, "now", root.maxsize(), "inches", root.winfo_fpixels("1i"))
    root.destroy()

root = tk.Tk()
zoom(root)
root.geometry("640x420+50+60")
show(root, "maximized, then 640x420+50+60")
zoom(root, False)
show(root, "and back")
root.destroy()
