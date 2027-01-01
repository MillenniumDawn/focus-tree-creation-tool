"""Exercise the frozen executable's Tcl/Tk runtime without opening the editor."""

import tkinter as tk
from tkinter import ttk


def check_tk_startup() -> None:
    """Fail on missing Tcl/Tk scripts, native libraries, or ttk theme resources.

    Also fail when Pillow can't show a picture, because every icon needs that.
    """
    # Imported here so a source install keeps running without the Pillow extra.
    from PIL import Image, ImageTk

    root = tk.Tk()
    root.withdraw()
    try:
        ttk.Label(root, text="Startup check").pack()
        picture = ImageTk.PhotoImage(Image.new("RGB", (1, 1)), master=root)
        ttk.Label(root, image=picture).pack()
        root.update_idletasks()
        root.update()
    finally:
        root.destroy()
