"""Windows entry point. Run --self-test to verify Tk and embedded data without opening a window."""
import sys
from w3compat.gui import App, main


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        import tkinter as tk
        from w3compat.profiles import index
        from w3compat.rebase import plan_script
        from w3compat.inventory import xxh32
        root = tk.Tk()
        root.withdraw()
        app = App(root)
        root.update_idletasks()
        if len(index()["bases"]["4.04"]) != 123 or len(app.tabs.tabs()) != 4 or not app.disable.get() or xxh32(b"") != "2CC5D05":
            raise SystemExit(2)
        old = b"one\ntwo\nthree\nfour\nfive\n"
        if plan_script(old.replace(b"one", b"first"), old, old.replace(b"five", b"last"), None)[0]["status"] != "candidate":
            raise SystemExit(3)
        if not index()["auto"]["ports"] or app.tabs.index("current") != 0:
            raise SystemExit(4)
        root.destroy()
    else:
        raise SystemExit(main())
