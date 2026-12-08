#!/usr/bin/env python3
"""WhatsApp send / mark-read. Checks the OS first, then runs macos/wa.py or linux/wa.py (the two share no code)."""
import os, runpy, sys

OS = "macos" if sys.platform == "darwin" else "linux" if sys.platform.startswith("linux") else None
if not OS:
    sys.exit(f"unsupported OS {sys.platform!r}: only macOS and Linux")
runpy.run_path(os.path.join(os.path.dirname(os.path.realpath(__file__)), OS, "wa.py"), run_name="__main__")
