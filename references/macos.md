# macOS

Reads WhatsApp Desktop's local SQLite database **read-only**: it never writes to it and makes no network calls. Replies
go through the WhatsApp app itself via [cua-driver](https://github.com/trycua/cua). Code: `scripts/macos/`.

## Before the brief
- If `health` shows `app_running=False`, run `open -a WhatsApp`, wait about 20 s, then rerun (the database only updates
  while the app runs). If the newest message is hours old, warn that the phone may not be syncing.

## Pitfalls
- **Permission prompt.** "… would like to access data from other apps" means macOS is protecting WhatsApp's container. Give
  **Full Disk Access** to the app that actually runs the scripts (Terminal/iTerm for Claude Code or the Antigravity CLI, or the
  agent's desktop app), then restart it. The user must do this; never click permission dialogs yourself.
- **No API route.** Personal accounts have no safe sending API: the protocol uses on-device keys, unofficial linked-device
  libraries risk a ban, and the Business API can't post to personal groups. Send through the app UI with `wa.py`.
- **Send guards (`wa.py`).** It opens the chat via sidebar search; the header must equal `--expect`; the composer must be
  empty (an existing draft is never touched); the typed text is read back before Send; afterwards the message must appear in
  the database as `Me:`. Single line only. Emoji and non-Latin scripts work.
- **Test sends.** Use the self-chat: search for your own name, and its header is `You`.
- **Marking read.** `mark-read` starts with All -> Unread and reads the chip (0 = nothing to do), then presses `More`
  (the "..." left of the "Chats" heading, id `TabBarButton_More`) -> `Select chats` -> `Read all` when the brief covered
  every unread chat, otherwise ticks just those rows -> `Read`. No chat is opened. The popup item needs a foreground click,
  so WhatsApp comes to the front for a moment. Never write the unread count to the database: it doesn't sync to the phone.
- **Search inside the Unread filter only finds unread chats**, so the sender switches to All before searching.
- **cua-driver not running.** `wa.py` then hangs. Start `cua-driver serve --socket ~/Library/Caches/cua-driver/cua-driver.sock` in the background; if it reports `permissions_pending`, the user must grant Accessibility/Screen Recording. After a timeout, check `wa_db.py read <pk> --last 2` before retrying.
- **Search hits.** Results can include message hits labelled with the chat name, so the chat click uses `nth: 0`. If the header stays on another chat, open it by hand and rerun `send` (it skips search when the header already matches).

Database schema: [`chatstorage-schema.md`](chatstorage-schema.md). UI automation: [`ui-automation.md`](ui-automation.md).
