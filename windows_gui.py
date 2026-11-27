"""Windows desktop client for the Raspberry Pi deployment agent."""
import argparse
import io
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText
import zipfile

HERE = Path(__file__).resolve().parent
REMOTE_AGENT = 'python3 -I "$HOME/.local/lib/rpiansible/pi_agent.py"'
MAX_ARCHIVE = 32 * 1024 * 1024
MAX_EXPANDED = 128 * 1024 * 1024
IGNORED = {"__pycache__", "venv", "env", "captures", "node_modules", "build",
           "dist", "outputs", "work", "tests"}
SOURCE_SUFFIXES = {".py", ".sh", ".json", ".toml", ".ini", ".cfg", ".yaml",
                   ".yml", ".txt", ".md", ".png", ".jpg", ".jpeg", ".ttf", ".otf",
                   ".csv", ".html", ".css", ".js", ".svg"}


def skipped(path):
    return (path.name.startswith(".") or path.name.lower() in IGNORED or
            path.is_symlink() or path.is_junction())


def package(source):
    if not (source / "main.py").is_file():
        raise ValueError("Choose the application folder containing main.py.")
    data = io.BytesIO()
    size = count = 0
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as archive:
        for directory, dirs, names in os.walk(source):
            folder = Path(directory)
            dirs[:] = sorted(name for name in dirs if not skipped(folder / name))
            for name in sorted(names):
                path = folder / name
                if skipped(path) or path.suffix.lower() not in SOURCE_SUFFIXES:
                    continue
                size += path.stat().st_size
                count += 1
                if size > MAX_EXPANDED or count > 3000:
                    raise ValueError("Source exceeds the Pi agent's extraction limits.")
                if path.suffix.lower() == ".sh":
                    archive.writestr(path.relative_to(source).as_posix(),
                                     path.read_bytes().replace(b"\r\n", b"\n"))
                else:
                    archive.write(path, path.relative_to(source).as_posix())
    result = data.getvalue()
    if len(result) > MAX_ARCHIVE:
        raise ValueError("Compressed deployment exceeds 32 MiB.")
    return result


def ssh_command(host, user, key, action):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", host):
        raise ValueError("Enter a hostname or IPv4 address without a port.")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", user):
        raise ValueError("Enter the Raspberry Pi account name.")
    ssh = shutil.which("ssh")
    if not ssh:
        raise ValueError("Install the Windows OpenSSH Client.")
    args = [ssh, "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
            "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=10",
            "-o", "ServerAliveCountMax=3"]
    if key:
        if not Path(key).is_file():
            raise ValueError("The selected SSH identity file does not exist.")
        args.extend(["-i", key, "-o", "IdentitiesOnly=yes"])
        known_hosts = Path(f"{key}.known_hosts")
        if known_hosts.is_file():
            args.extend(["-o", f"UserKnownHostsFile={known_hosts}"])
    return [*args, f"{user}@{host}", f"{REMOTE_AGENT} {action}"]


class Client:
    def __init__(self, root, host="raspberrypi.local", user="", key="", source=None):
        self.root = root
        root.title("RPiAnsible")
        root.geometry("815x535")
        root.minsize(630, 440)
        panel = ttk.Frame(root, padding=14)
        panel.pack(fill="both", expand=True)
        panel.columnconfigure(1, weight=1)
        self.host = tk.StringVar(value=host)
        self.user = tk.StringVar(value=user)
        self.source = tk.StringVar(value=source or str(HERE.parent / "RpiSensorHat"))
        self.key = tk.StringVar(value=key)
        for row, (label, value, picker) in enumerate((
            ("Pi hostname", self.host, None), ("SSH user", self.user, None),
            ("SSH key (optional)", self.key, filedialog.askopenfilename),
            ("Application folder", self.source, filedialog.askdirectory),
        )):
            ttk.Label(panel, text=label).grid(row=row, column=0, sticky="w", padx=(0, 12))
            ttk.Entry(panel, textvariable=value).grid(row=row, column=1, sticky="ew", pady=4)
            if picker:
                ttk.Button(panel, text="Browse",
                           command=lambda p=picker, v=value: self.browse(p, v)).grid(
                               row=row, column=2, padx=(8, 0))
        self.buttons = []
        for row, actions in enumerate((
            (("Deploy app", "deploy"), ("Start / restart", "restart"), ("Stop", "stop"),
             ("Status", "status"), ("Logs", "logs"), ("Roll back app", "rollback")),
            (("Enable at boot", "enable"), ("Disable at boot", "disable"),
             ("Update Pi agent", "update-agent"), ("Roll back Pi agent", "rollback-agent")),
        ), start=4):
            bar = ttk.Frame(panel)
            bar.grid(row=row, column=0, columnspan=3, sticky="w", pady=(8, 0))
            for label, action in actions:
                button = ttk.Button(bar, text=label,
                                    command=lambda a=action, l=label: self.start(a, l))
                button.pack(side="left", padx=(0, 6))
                self.buttons.append(button)
        self.output = ScrolledText(panel, wrap="word", height=12, state="disabled")
        self.output.grid(row=6, column=0, columnspan=3, sticky="nsew", pady=(12, 0))
        panel.rowconfigure(6, weight=1)
        self.results = queue.Queue()

    def browse(self, picker, variable):
        choice = picker(parent=self.root)
        if choice:
            variable.set(choice)

    def append(self, line):
        self.output.configure(state="normal")
        self.output.insert("end", line + "\n")
        self.output.see("end")
        self.output.configure(state="disabled")

    def start(self, action, label):
        try:
            args = ssh_command(self.host.get().strip(), self.user.get().strip(),
                               self.key.get().strip(), action)
        except ValueError as exc:
            messagebox.showerror("Connection settings", str(exc), parent=self.root)
            return

        source = Path(self.source.get().strip())
        for button in self.buttons:
            button.state(["disabled"])
        self.append(f"\n{label} in progress…")
        threading.Thread(target=self.execute, args=(args, source, action), daemon=True).start()
        self.root.after(80, self.poll)

    def execute(self, args, source, action):
        try:
            payload = None
            if action == "deploy":
                payload = package(source)
            elif action == "update-agent":
                payload = (HERE / "pi_agent.py").read_bytes()
            result = subprocess.run(args, input=payload if payload is not None else b"",
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    timeout=180, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            output = result.stdout.decode("utf-8", errors="replace").strip()
            status = "Done." if result.returncode == 0 else f"Failed with exit code {result.returncode}."
            self.results.put(f"{output}\n{status}" if output else status)
        except subprocess.TimeoutExpired:
            self.results.put("Timed out. Check Status and Logs before retrying.")
        except (OSError, ValueError) as exc:
            self.results.put(str(exc))

    def poll(self):
        try:
            message = self.results.get_nowait()
        except queue.Empty:
            self.root.after(80, self.poll)
            return
        self.append(message)
        for button in self.buttons:
            button.state(["!disabled"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="raspberrypi.local")
    parser.add_argument("--user", default="")
    parser.add_argument("--key", default="")
    parser.add_argument("--source")
    settings = parser.parse_args()
    window = tk.Tk()
    Client(window, **vars(settings))
    window.mainloop()
