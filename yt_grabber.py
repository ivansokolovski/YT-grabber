#!/usr/bin/env python3
"""YT grabber - a small tkinter GUI around yt-dlp for MP3 / MP4 downloads."""

import os
import queue
import re
import shutil
import signal
import subprocess
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

HOME = os.path.expanduser("~")
MUSIC_DIR = os.path.join(HOME, "Music")
VIDEOS_DIR = os.path.join(HOME, "Videos")

# Launched from the app menu, ~/.bashrc is not read, so add these explicitly.
EXTRA_PATHS = [os.path.join(HOME, ".local", "bin"), os.path.join(HOME, ".deno", "bin")]

DONE_COLOR = "#2e7d32"       # green tint for "Done!"
DONE_CLEAR_MS = 5000         # "Done!" disappears after this long
ACCENT = "#3b7dd8"           # Download button (white text)
ACCENT_HOVER = "#3270c4"
ACCENT_PRESSED = "#2a5fa8"
ACCENT_DISABLED = "#a9c3e6"  # while a download is running

PROG_RE = re.compile(r"^PROG (\d+|NA)/(\d+(?:\.\d+)?|NA)\s*$")
ITEM_RE = re.compile(r"^\[download\] Downloading item (\d+) of (\d+)")
CONVERT_PREFIXES = ("[ExtractAudio]", "[Merger]", "[VideoConvertor]", "[VideoRemuxer]",
                    "[FixupM3u8]", "[FixupM4a]", "[EmbedThumbnail]", "[Metadata]",
                    "[ThumbnailsConvertor]")


def build_env():
    env = os.environ.copy()
    parts = [p for p in env.get("PATH", "").split(os.pathsep) if p]
    for p in reversed(EXTRA_PATHS):
        if p not in parts:
            parts.insert(0, p)
    for p in ("/usr/local/bin", "/usr/bin", "/bin"):
        if p not in parts:
            parts.append(p)
    env["PATH"] = os.pathsep.join(parts)
    env["PYTHONUNBUFFERED"] = "1"
    return env


class App:
    def __init__(self, root):
        self.root = root
        self.env = build_env()
        self.proc = None
        self.cancelled = False
        self.queue = queue.Queue()
        self.item = None  # (n, total) for playlists
        self.last_error = None
        self.clear_id = None  # pending timer that clears "Done!"

        root.title("YT grabber")
        root.minsize(560, 440)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("Accent.TButton", foreground="white", background=ACCENT,
                        lightcolor=ACCENT, darkcolor=ACCENT, bordercolor=ACCENT_PRESSED)
        states = [("disabled", ACCENT_DISABLED), ("pressed", ACCENT_PRESSED),
                  ("active", ACCENT_HOVER)]
        style.map("Accent.TButton", background=states, lightcolor=states, darkcolor=states,
                  bordercolor=[("disabled", ACCENT_DISABLED)],
                  foreground=[("disabled", "#eef3fa")])

        self.url_var = tk.StringVar()
        self.fmt_var = tk.StringVar(value="mp3")
        self.playlist_var = tk.BooleanVar(value=False)
        self.folder_var = tk.StringVar(value=MUSIC_DIR)
        self.status_var = tk.StringVar(value="Ready.")
        self.status_var.trace_add("write", self.on_status_change)

        self._build_ui()
        root.bind("<Return>", lambda e: self.start())
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after_id = self.root.after(100, self.poll_queue)

    # ---------- UI ----------
    def _build_ui(self):
        f = ttk.Frame(self.root, padding=12)
        f.grid(sticky="nsew")
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        f.columnconfigure(1, weight=1)

        ttk.Label(f, text="Link:").grid(row=0, column=0, sticky="w", pady=4)
        self.url_entry = ttk.Entry(f, textvariable=self.url_var)
        self.url_entry.grid(row=0, column=1, sticky="ew", padx=6)
        ttk.Button(f, text="Paste", command=self.paste).grid(row=0, column=2, sticky="ew")

        ttk.Label(f, text="Format:").grid(row=1, column=0, sticky="w", pady=4)
        opts = ttk.Frame(f)
        opts.grid(row=1, column=1, columnspan=2, sticky="w", padx=6)
        ttk.Radiobutton(opts, text="MP3 (audio)", value="mp3", variable=self.fmt_var,
                        command=self.on_format_change).pack(side="left")
        ttk.Radiobutton(opts, text="MP4 (video)", value="mp4", variable=self.fmt_var,
                        command=self.on_format_change).pack(side="left", padx=(12, 0))
        ttk.Checkbutton(opts, text="Whole playlist",
                        variable=self.playlist_var).pack(side="left", padx=(24, 0))

        ttk.Label(f, text="Save to:").grid(row=2, column=0, sticky="w", pady=4)
        ttk.Entry(f, textvariable=self.folder_var).grid(row=2, column=1, sticky="ew", padx=6)
        ttk.Button(f, text="Browse…", command=self.browse).grid(row=2, column=2, sticky="ew")

        btns = ttk.Frame(f)
        btns.grid(row=3, column=0, columnspan=3, sticky="w", pady=(10, 6))
        self.dl_btn = ttk.Button(btns, text="Download", command=self.start,
                                 style="Accent.TButton")
        self.dl_btn.pack(side="left")
        self.cancel_btn = ttk.Button(btns, text="Cancel", command=self.cancel, state="disabled")
        self.cancel_btn.pack(side="left", padx=6)
        ttk.Button(btns, text="Open folder", command=self.open_folder).pack(side="left")

        self.progress = ttk.Progressbar(f, mode="determinate", maximum=100)
        self.progress.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(4, 2))
        self.status_label = ttk.Label(f, textvariable=self.status_var)
        self.status_label.grid(row=5, column=0, columnspan=3, sticky="w")

        logf = ttk.Frame(f)
        logf.grid(row=6, column=0, columnspan=3, sticky="nsew", pady=(8, 0))
        f.rowconfigure(6, weight=1)
        logf.columnconfigure(0, weight=1)
        logf.rowconfigure(0, weight=1)
        self.log = tk.Text(logf, height=12, wrap="word", state="disabled",
                           font=("monospace", 9))
        self.log.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(logf, orient="vertical", command=self.log.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.log.configure(yscrollcommand=sb.set)

        self.url_entry.focus_set()

    # ---------- small actions ----------
    def paste(self):
        try:
            text = self.root.clipboard_get().strip()
        except tk.TclError:
            self.status_var.set("Clipboard is empty.")
            return
        self.url_var.set(text)

    def on_format_change(self):
        # Swap the default folder only if the user hasn't chosen a custom one.
        current = os.path.normpath(os.path.expanduser(self.folder_var.get().strip() or "~"))
        if self.fmt_var.get() == "mp4" and current in (MUSIC_DIR, HOME):
            self.folder_var.set(VIDEOS_DIR)
        elif self.fmt_var.get() == "mp3" and current in (VIDEOS_DIR, HOME):
            self.folder_var.set(MUSIC_DIR)

    def browse(self):
        initial = os.path.expanduser(self.folder_var.get().strip())
        if not os.path.isdir(initial):
            initial = HOME
        d = filedialog.askdirectory(initialdir=initial, title="Save to")
        if d:
            self.folder_var.set(d)

    def folder(self):
        return os.path.normpath(os.path.expanduser(self.folder_var.get().strip() or HOME))

    def open_folder(self):
        d = self.folder()
        os.makedirs(d, exist_ok=True)
        subprocess.Popen(["xdg-open", d], env=self.env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def on_status_change(self, *_):
        # Any new status cancels a pending "Done!" clear; only "Done!" is green.
        if self.clear_id is not None:
            self.root.after_cancel(self.clear_id)
            self.clear_id = None
        if self.status_var.get() == "Done!":
            self.status_label.configure(foreground=DONE_COLOR)
            self.clear_id = self.root.after(DONE_CLEAR_MS, self.clear_done)
        else:
            self.status_label.configure(foreground="")

    def clear_done(self):
        self.clear_id = None
        self.status_var.set("")

    def log_line(self, line):
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def set_running(self, running):
        self.dl_btn.configure(state="disabled" if running else "normal")
        self.cancel_btn.configure(state="normal" if running else "disabled")

    # ---------- download ----------
    def start(self):
        if self.proc is not None:
            return
        url = self.url_var.get().strip()
        if not url:
            self.status_var.set("Please enter a link.")
            return
        ytdlp = shutil.which("yt-dlp", path=self.env["PATH"])
        if not ytdlp:
            messagebox.showerror(
                "yt-dlp not found",
                "Could not find yt-dlp.\n\nExpected it at ~/.local/bin/yt-dlp "
                "(searched: " + ", ".join(EXTRA_PATHS) + " and the system PATH).")
            return
        dest = self.folder()
        try:
            os.makedirs(dest, exist_ok=True)
        except OSError as e:
            messagebox.showerror("Folder error", f"Cannot use folder:\n{dest}\n\n{e}")
            return

        cmd = [ytdlp, "--newline",
               "--yes-playlist" if self.playlist_var.get() else "--no-playlist"]
        if self.fmt_var.get() == "mp3":
            cmd += ["-x", "--audio-format", "mp3", "--audio-quality", "0"]
        else:
            cmd += ["-t", "mp4"]
        cmd += ["--embed-thumbnail", "--embed-metadata",
                "-P", dest, "-o", "%(title)s.%(ext)s",
                "--progress-template",
                "download:PROG %(progress.downloaded_bytes)s/"
                "%(progress.total_bytes,progress.total_bytes_estimate)s",
                "--", url]

        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self.progress.configure(mode="determinate", value=0)
        self.cancelled = False
        self.item = None
        self.last_error = None
        self.status_var.set("Starting…")
        self.set_running(True)

        try:
            self.proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                bufsize=1, env=self.env, start_new_session=True)
        except OSError as e:
            self.proc = None
            self.set_running(False)
            messagebox.showerror("Could not start yt-dlp", str(e))
            self.status_var.set(f"Error: {e}")
            return
        threading.Thread(target=self.reader, args=(self.proc,), daemon=True).start()

    def reader(self, proc):
        for line in proc.stdout:
            line = line.rstrip("\r\n")
            m = PROG_RE.match(line)
            if m:
                self.queue.put(("prog", m.group(1), m.group(2)))
            else:
                self.queue.put(("line", line))
        proc.stdout.close()
        self.queue.put(("done", proc.wait()))

    def poll_queue(self):
        try:
            while True:
                msg = self.queue.get_nowait()
                kind = msg[0]
                if kind == "prog":
                    self.on_progress(msg[1], msg[2])
                elif kind == "line":
                    self.on_line(msg[1])
                elif kind == "done":
                    self.on_done(msg[1])
        except queue.Empty:
            pass
        self.after_id = self.root.after(100, self.poll_queue)

    def prefix(self):
        return f"[{self.item[0]}/{self.item[1]}] " if self.item else ""

    def on_progress(self, done, total):
        if self.cancelled:
            return
        if done != "NA" and total != "NA" and float(total) > 0:
            pct = min(100.0, int(done) * 100.0 / float(total))
            if str(self.progress.cget("mode")) != "determinate":
                self.progress.stop()
                self.progress.configure(mode="determinate")
            self.progress.configure(value=pct)
            self.status_var.set(f"{self.prefix()}Downloading… {pct:.0f}%")
        else:
            if str(self.progress.cget("mode")) != "indeterminate":
                self.progress.configure(mode="indeterminate")
                self.progress.start(15)
            self.status_var.set(f"{self.prefix()}Downloading…")

    def on_line(self, line):
        self.log_line(line)
        if self.cancelled:
            return
        m = ITEM_RE.match(line)
        if m:
            self.item = (m.group(1), m.group(2))
            self.status_var.set(f"{self.prefix()}Downloading…")
        elif line.startswith(CONVERT_PREFIXES):
            self.status_var.set(f"{self.prefix()}Converting…")
        elif line.startswith("ERROR:"):
            self.last_error = line[len("ERROR:"):].strip()

    def on_done(self, rc):
        self.proc = None
        self.set_running(False)
        self.progress.stop()
        self.progress.configure(mode="determinate")
        if self.cancelled:
            self.progress.configure(value=0)
            self.status_var.set("Cancelled.")
        elif rc == 0:
            self.progress.configure(value=100)
            self.status_var.set("Done!")
        else:
            msg = self.last_error or f"yt-dlp exited with code {rc}"
            self.status_var.set(f"Error: {msg}")

    def kill_proc(self):
        proc = self.proc
        if proc is None or proc.poll() is not None:
            return
        # yt-dlp runs in its own session; signal the whole group so ffmpeg dies too.
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                proc.kill()

    def cancel(self):
        if self.proc is None:
            return
        self.cancelled = True
        self.status_var.set("Cancelling…")
        self.kill_proc()

    def on_close(self):
        self.cancelled = True
        self.kill_proc()
        self.root.after_cancel(self.after_id)
        if self.clear_id is not None:
            self.root.after_cancel(self.clear_id)
        self.root.destroy()


def main():
    root = tk.Tk(className="yt-grabber")  # matches StartupWMClass in the .desktop file
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
