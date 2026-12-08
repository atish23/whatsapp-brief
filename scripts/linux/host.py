"""Linux side of wa_db.py: there is no desktop app, so wa_sync.mjs first copies WhatsApp Web's data into a database
shaped like the macOS one (in $XDG_RUNTIME_DIR, cleared at logout)."""
import os, subprocess, sys

os.umask(0o077)  # everything written here is private chat content
BASE = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or os.path.expanduser("~/.cache"), "whatsapp-brief")
THIS_COMPUTER = "this computer"
NOT_RUNNING = "WhatsApp Web window is not open."


def refresh(since=None, chat=None, last=0):
    """Sync from WhatsApp Web (opens its window if needed). Exits with the reason if that fails."""
    cmd = ["node", os.path.join(os.path.dirname(os.path.realpath(__file__)), "wa_sync.mjs"), BASE]
    if since:
        cmd += ["--since", str(int(since))]
    if chat:
        cmd += ["--chat", chat, "--last", str(last)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        sys.exit("wa_sync: timed out after 10 min")
    if r.returncode:
        sys.exit(r.stderr.strip() or "wa_sync failed")


def app_running():
    return True  # refresh() just succeeded


def shrink(src, dst, px, quality):
    try:
        subprocess.run(["magick", src, "-thumbnail", f"{px}x{px}>", "-quality", str(quality), dst], capture_output=True)
    except FileNotFoundError:
        pass  # no ImageMagick: callers fall back to the original file
