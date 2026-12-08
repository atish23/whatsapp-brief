# Linux

There is no WhatsApp Desktop, so the skill uses WhatsApp Web in its own Chrome/Chromium/Brave window. Code:
`scripts/linux/`. Needs Node.js 22.13+. cua-driver, `open -a` and Full Disk Access do not apply.

## Before the brief
- `health` opens the window if it is closed. First run: the user scans the QR code in it, then rerun.
- A first run takes about 40 s (browser start), later ones a few seconds.

## How it works
- Reading: `wa_sync.mjs` copies the page's data into `$XDG_RUNTIME_DIR/whatsapp-brief`, shaped like the macOS database.
  Nothing is marked read. Only the most-reacted images are downloaded. Locked chats are skipped.
- `send` opens the chat (which marks it read), types, reads the text back, presses Send, confirms, and closes the chat.
  Test sends: `You`.
- `mark-read` calls what the chat list's "Mark as read" does and opens nothing.

## Pitfalls
- The window's profile is `~/.local/share/whatsapp-brief/chrome-profile`. Its DevTools port is on 127.0.0.1, so any local
  program can control that window while it is open.
- Don't leave a chat open in that window: new messages in an open chat are marked read.
- A JavaScript error from `wa_sync` or `wa_web` probably means a WhatsApp Web update renamed an internal module.
