"""macOS side of wa_db.py: read WhatsApp Desktop's own database."""
import os, subprocess

BASE = os.path.expanduser("~/Library/Group Containers/group.net.whatsapp.WhatsApp.shared")
THIS_COMPUTER = "this Mac"
NOT_RUNNING = "WhatsApp not running -> DB is not receiving new messages. `open -a WhatsApp`, wait ~20s, rerun."


def refresh(since=None, chat=None, last=0):
    pass  # the app keeps its database up to date


def app_running():
    return subprocess.run(["pgrep", "-x", "WhatsApp"], capture_output=True).returncode == 0


def shrink(src, dst, px, quality):
    subprocess.run(["sips", "-Z", str(px), "-s", "format", "jpeg", "-s", "formatOptions", str(quality), src, "--out", dst],
                   capture_output=True)
