"""English desktop front end. No settings are persisted and no game is launched."""
from datetime import datetime
import json
from pathlib import Path
import queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from . import __version__
from .automatic import automatic, documents
from .install import install
from .migration import migrate, snapshot
from .profiles import VERSIONS
from .rebase import git_executable
from .transaction import rollback


class App:
    def __init__(self, win):
        self.win = win
        win.title("W3 Compat  |  Mod migration")
        win.geometry("1040x780")
        win.minsize(840, 640)
        win.configure(bg="#142837")
        self.pending = queue.Queue()
        self.busy = False
        self.buttons = []
        self.values = {}
        style = ttk.Style()
        if "clam" in style.theme_names():
            style.theme_use("clam")
        font = "Segoe UI" if sys.platform == "win32" else "TkDefaultFont"
        style.configure(".", font=(font, 10), background="#f5f6f7", foreground="#192f3d")
        style.configure("TEntry", fieldbackground="white", padding=5)
        style.configure("TButton", padding=(9, 5))
        style.configure("Go.TButton", background="#126857", foreground="white", font=(font, 10, "bold"))
        style.map("Go.TButton", background=[("active", "#095245"), ("disabled", "#819998")])
        style.configure("TNotebook.Tab", padding=(15, 8))
        banner = tk.Frame(win, bg="#142837")
        banner.pack(fill="x", padx=22, pady=13)
        tk.Label(banner, text="W3 COMPAT", font=(font, 18, "bold"), bg="#142837", fg="#ffffff").pack(side="left")
        tk.Label(banner, text="   /   Mod migration to 5.02", bg="#142837", fg="#a0dcd0",
                 font=(font, 12)).pack(side="left")
        tk.Label(banner, text="OFFLINE     v" + __version__, bg="#142837", fg="#c3d0d7",
                 font=(font, 10)).pack(side="right")
        body = ttk.Frame(win, padding=(18, 14))
        body.pack(fill="both", expand=True)
        tabs = self.tabs = ttk.Notebook(body)
        tabs.pack(fill="both", expand=True)
        auto, setup, review, restore = [ttk.Frame(tabs, padding=15) for _ in range(4)]
        for tab, title in zip((auto, setup, review, restore), ("Auto Migrate", "Advanced", "Review & install", "Restore")):
            tabs.add(tab, text=title)
            tab.columnconfigure(1, weight=1)
        docs = documents()
        cfg = docs / "The Witcher 3" / "mods.settings"

        def field(tab, row, key, label, default="", file=False):
            ttk.Label(tab, text=label).grid(row=row, column=0, sticky="w", padx=(0, 14), pady=4)
            var = self.values.setdefault(key, tk.StringVar(value=str(default)))
            entry = ttk.Entry(tab, textvariable=var)
            entry.grid(row=row, column=1, sticky="ew", padx=4, pady=4)
            def browse():
                value = (filedialog.askopenfilename if file else filedialog.askdirectory)(parent=win, title=label)
                if value:
                    var.set(str(Path(value)))
            ttk.Button(tab, text="Browse…", command=browse).grid(row=row, column=2, padx=(5, 0), pady=4)

        def note(tab, row, text):
            ttk.Label(tab, text=text, wraplength=770, justify="left", foreground="#496473").grid(
                row=row, column=0, columnspan=3, sticky="w", pady=(4, 8))

        def bar(tab, row, actions):
            line = ttk.Frame(tab)
            line.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(10, 4))
            for title, action, accent in actions:
                btn = ttk.Button(line, text=title, command=action, style="Go.TButton" if accent else "TButton")
                btn.pack(side="left", padx=(0, 9))
                self.buttons.append(btn)

        ttk.Label(auto, text="Migrate installed mods to 5.02", font=(font, 15, "bold")).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))
        note(auto, 1, "Update the game first. Close the game and mod managers, then choose the folder containing "
             "Mods and content. Auto Migrate applies changes immediately and saves originals under .w3compat.")
        field(auto, 2, "game", "Game folder")
        self.disable = tk.BooleanVar(value=True)
        ttk.Checkbutton(auto, text="Disable incompatible mods and components to prioritize startup (recommended)",
                        variable=self.disable).grid(row=3, column=0, columnspan=3, sticky="w", pady=(6, 2))
        note(auto, 4, "Disabled files are moved to recovery. A save may need disabled content. "
             "Uncheck to stop if disabling is needed. An exact known compiler failure can also repair mods.settings.")
        bar(auto, 5, [("Auto Migrate", lambda: self.start("auto"), True),
                      ("Check only", lambda: self.start("plan"), False),
                      ("Restore…", lambda: self.tabs.select(3), False)])
        self.summary = ScrolledText(auto, wrap="word", height=9, font=("Consolas", 10), relief="flat",
                                    padx=10, pady=8, background="#ffffff", foreground="#142837")
        self.summary.grid(row=6, column=0, columnspan=3, sticky="nsew", pady=6)
        self.summary.insert("1.0", "Results and disabled components will appear here.\n\n"
                            "The game is never launched. Test on a separate save after migration.")
        self.summary.configure(state="disabled")
        auto.rowconfigure(6, weight=1)
        note(setup, 0, "Select a 5.02 installation. Work on a copy of your mods first. Leave the source folder empty "
             "to use the Mods and dlc folders inside the target game.")
        field(setup, 1, "game", "Target game folder")
        field(setup, 2, "mods", "Mod source root (optional)")
        field(setup, 3, "settings", "Current mods.settings", cfg if cfg.is_file() else "", True)
        field(setup, 4, "output", "Private work folder", docs / "W3 Compat")
        ttk.Label(setup, text="Old game version").grid(row=5, column=0, sticky="w")
        self.version = tk.StringVar(value="Diagnose only")
        ttk.Combobox(setup, state="readonly", values=("Diagnose only", *VERSIONS, "Use old scripts below"),
                     textvariable=self.version).grid(row=5, column=1, sticky="ew", padx=4, pady=4)
        field(setup, 6, "base", "Old scripts / snapshot")
        field(setup, 7, "before", "Old mods.settings", file=True)
        field(setup, 8, "inventory", "MergeInventory.xml", file=True)
        field(setup, 9, "log", "Compiler log", file=True)
        note(setup, 10, "Choose a version to recover known old scripts locally, or select “Use old scripts below” "
             "for your own content/content0/scripts folder. Old settings, merge inventory and log are optional.")
        bar(setup, 11, [("Preview migration", lambda: self.start("preview"), True),
                        ("Capture native snapshot", lambda: self.start("snapshot"), False)])
        field(review, 0, "preview", "Preview folder")
        self.report = ScrolledText(review, wrap="word", height=11, font=("Consolas", 10), relief="flat",
                                   padx=10, pady=8, background="#ffffff", foreground="#142837")
        self.report.grid(row=1, column=0, columnspan=3, sticky="nsew", pady=6)
        review.rowconfigure(1, weight=1)
        self.flags = {}
        for row, (key, label) in enumerate((
            ("groups", "Include complete merge groups and update verified source hashes in MergeInventory.xml"),
            ("partial", "Allow partial installation. Unresolved dependencies can still prevent the game from starting."),
            ("trusted", "I verified that my unrecognized old script folder is the correct baseline.")), 2):
            self.flags[key] = tk.BooleanVar()
            ttk.Checkbutton(review, text=label, variable=self.flags[key]).grid(row=row, column=0,
                            columnspan=3, sticky="w", pady=3)
        bar(review, 5, [("Read report", lambda: self.show("migration.md"), False),
                        ("View diff", lambda: self.show("preview.diff"), False),
                        ("Recheck only", lambda: self.start("check"), False),
                        ("Install reviewed files…", lambda: self.start("install"), True)])
        note(restore, 0, "For Auto Migrate select the game folder and its .w3compat run. For Advanced installs with Script Merger, "
             "select the same inventory file. External edits will block restoration.")
        field(restore, 1, "restore_root", "Original mod root")
        field(restore, 2, "transaction", "Transaction folder")
        field(restore, 3, "restore_inventory", "MergeInventory.xml", file=True)
        bar(restore, 4, [("Check recovery", lambda: self.start("inspect"), False),
                         ("Restore originals…", lambda: self.start("restore"), True)])
        self.status = tk.StringVar(value="Ready. Preview does not change your game." if git_executable() else
                                   "Using the built-in merge engine. Git for Windows is optional for complex merges.")
        self.progress = ttk.Progressbar(body, mode="indeterminate")
        self.progress.pack(fill="x", pady=(12, 6))
        ttk.Label(body, textvariable=self.status, wraplength=800).pack(anchor="w")
        win.protocol("WM_DELETE_WINDOW", self.close)
        win.after(100, self.poll)

    def close(self):
        if self.busy:
            messagebox.showinfo("Working", "Please wait for the operation to finish.")
        else:
            self.win.destroy()

    def show(self, name):
        try:
            folder = self.values["preview"].get().strip()
            if not folder:
                raise ValueError("Select a preview folder.")
            path = Path(folder) / name
            with path.open("rb") as f:
                data = f.read(2_000_001)
            text = data[:2_000_000].decode("utf-8", errors="replace")
            if len(data) > 2_000_000:
                text += "\n\nOpen the file in a text editor for the full report."
            self.report.configure(state="normal")
            self.report.delete("1.0", "end")
            self.report.insert("1.0", text)
            self.report.configure(state="disabled")
            self.tabs.select(2)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Cannot open preview", str(exc))

    def start(self, mode):
        if self.busy:
            return
        values = {k: Path(v.get().strip()) if v.get().strip() else None for k, v in self.values.items()}
        flags = {k: v.get() for k, v in self.flags.items()}
        version = self.version.get()
        disable = self.disable.get()
        try:
            if mode in ("auto", "plan"):
                root = values["game"]
                if not root:
                    raise ValueError("Choose the updated game folder.")
                task = lambda: automatic(root, check=mode == "plan", disable=disable)
            elif mode in ("restore", "inspect"):
                if not values["restore_root"] or not values["transaction"]:
                    raise ValueError("Select the original mod root and transaction.")
                root = values["restore_root"]
                task = lambda: rollback(root, values["transaction"], mode == "restore", values["restore_inventory"])
            else:
                game, output = values["game"], values["output"]
                if not game or not output:
                    raise ValueError("Choose the game and private work folder.")
                root = values["mods"] or game
                folder = output / (mode + "-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
                args = dict(mods_root=values["mods"], settings_path=values["settings"],
                            before_settings=values["before"], inventory_path=values["inventory"], log=values["log"])
                if version in VERSIONS:
                    args.update(from_version=version)
                elif version == "Use old scripts below" and mode != "snapshot":
                    if not values["base"]:
                        raise ValueError("Select the old vanilla scripts or snapshot folder.")
                    args.update(base_scripts=values["base"])
                if mode == "snapshot":
                    task = lambda: snapshot(game, folder, values["settings"])
                elif mode == "preview":
                    task = lambda: migrate(game, folder, **args)
                else:
                    if not values["preview"]:
                        raise ValueError("Generate or select a preview first.")
                    task = lambda: install(game, values["preview"], output / "transactions", **args,
                                           include_merges=flags["groups"], allow_partial=flags["partial"],
                                           trust_base=flags["trusted"], apply=mode == "install")
            if mode in ("install", "restore"):
                prompt = f"{mode.title()} files in\n{root}\n"
                if mode == "install":
                    prompt += f"\nBackups: {output / 'transactions'}\n"
                    if flags["groups"]:
                        prompt += f"\nInventory: {values['inventory']}\n"
                    if flags["partial"]:
                        prompt += "\nPartial installation is enabled. Some mods may not work.\n"
                if not messagebox.askyesno("Confirm file changes", prompt + "\nContinue?", default="no"):
                    return
            self.busy = True
            self.status.set(mode.title() + " in progress. Please keep the game and mod editors closed.")
            self.progress.start(12)
            for b in self.buttons:
                b.configure(state="disabled")
            def worker():
                try:
                    self.pending.put((mode, task(), root, values["inventory"], None))
                except Exception as exc:
                    self.pending.put((mode, {}, root, None, str(exc)))
            threading.Thread(target=worker).start()
        except (ValueError, OSError) as exc:
            messagebox.showerror("Check setup", str(exc))

    def poll(self):
        try:
            mode, result, root, inv, error = self.pending.get_nowait()
        except queue.Empty:
            self.win.after(100, self.poll)
            return
        self.busy = False
        self.progress.stop()
        for b in self.buttons:
            b.configure(state="normal")
        if error is not None:
            self.status.set("Stopped. Review the error before retrying.")
            messagebox.showerror("W3 Compat", error)
        elif mode in ("auto", "plan"):
            report = Path(result["report"])
            self.summary.configure(state="normal")
            self.summary.delete("1.0", "end")
            try:
                with report.open(encoding="utf-8") as f:
                    self.summary.insert("1.0", f.read(250000))
            except OSError as exc:
                self.summary.insert("1.0", "Report unavailable. " + str(exc))
            self.summary.configure(state="disabled")
            self.tabs.select(0)
            if result.get("transaction"):
                self.values["restore_root"].set(str(root))
                self.values["transaction"].set(result["transaction"])
                self.values["restore_inventory"].set("")
            self.status.set(result["status"].replace("_", " ").title() + "   /   " + str(report))
        elif mode == "preview":
            for flag in self.flags.values():
                flag.set(False)
            self.values["preview"].set(str(Path(result["report"]).parent))
            self.values["restore_root"].set(str(root))
            self.show("migration.md")
            self.status.set(f"{result['scripts']} scripts inspected  /  {result['candidates']} proposed  /  "
                            f"{result['conflicts']} conflicts. Review skipped files and dependencies.")
        else:
            if mode == "install":
                self.values["restore_root"].set(str(root))
                self.values["transaction"].set(result["transaction"])
                self.values["restore_inventory"].set(str(inv or ""))
                self.tabs.select(3)
            self.status.set(f"{mode.title()} finished. Gameplay has not been tested.")
            messagebox.showinfo("W3 Compat", json.dumps(result, ensure_ascii=False, indent=2))
        self.win.after(100, self.poll)


def main():
    win = tk.Tk()
    App(win)
    win.mainloop()
    return 0
