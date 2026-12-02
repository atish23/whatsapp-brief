---
name: whatsapp-unread-triage
description: Summarize and reply to WhatsApp chats on macOS.
version: 0.1.0
author: Hermes
license: MIT
platforms: [macos]
metadata:
  hermes:
    tags: [WhatsApp, Summarization, Messaging, SQLite, Desktop-Automation]
    related_skills: [computer-use]
---

# WhatsApp Summary and Replies (macOS desktop app)

Reads the WhatsApp desktop app's local SQLite database read-only and produces a token-lean brief: action items, the
crux of every chat, links worth opening, and the most-reacted memes as a clickable thumbnail gallery. It can also send
short approved replies (birthday or anniversary wishes) through the app UI. It never marks chats read while reading, never
writes to the DB, never auto-sends, and uses no WhatsApp API. Python stdlib plus macOS `sips`; sending needs the `cua-driver` CLI.

## When to Use
- "Summarize my WhatsApp", "read my unread", "what did I miss"
- "Today's / yesterday's messages from <group>", "what happened in <group>"
- "Any important links?", "show me the top memes"
- "Wish them happy birthday", "reply in <group>" (approval-gated)

## Prerequisites
- WhatsApp desktop app installed, logged in and RUNNING (the DB only fills while it runs; the phone must be syncing).
- Read access to `~/Library/Group Containers/group.net.whatsapp.WhatsApp.shared/`. If macOS keeps showing "Hermes would
  like to access data from other apps", the user must add the RUNNING Hermes bundle to Full Disk Access (see Pitfalls).
- Sending only: the `cua-driver` CLI (`hermes computer-use install`) with Accessibility permission.
- Scripts: `scripts/wa_db.py` (reader) and `scripts/wa.py` (UI sender). Schema notes are in `references/chatstorage-schema.md`,
  UI mechanics in `references/ui-fallback.md`. Load them with `skill_view` (file_path="references/<file>") when needed.

## How to Run
Invoke through the `terminal` tool, write the output to a file, then load it with `read_file`:
```
S=~/.hermes/skills/productivity/whatsapp-unread-triage/scripts
python3 $S/wa_db.py health
python3 $S/wa_db.py brief --out $TMPDIR/wa.txt                    # unread chats
python3 $S/wa_db.py brief --day yesterday --out $TMPDIR/wa.txt    # a calendar day
```

## Quick Reference
```
wa_db.py health                                   app running? newest stored message age
wa_db.py list                                     unread chats (count should equal the app's Unread chip)
wa_db.py brief                                    FOR YOU + LINKS + TOP MEDIA + transcripts, unread scope
wa_db.py brief --day today|yesterday|YYYY-MM-DD   calendar day, local midnight to midnight
wa_db.py brief --since 24h                        rolling window ("what did I miss")
wa_db.py read <pk|name> [--last N | --since 6h]   one chat (ambiguous name -> lists pks; use a pk)
wa_db.py digest | since 12h                       transcripts only
  opts: --grep TEXT (chat-name filter)  --ctx 2  --clip 400 (prose only; links never clipped)  --max 250 (0 = all)
        --include-spam  --no-transcript  --out FILE (prints size + token estimate)
wa.py send "<search text>" "<one line>" --expect "<exact header>"   send ONE approved message
wa.py skip "<chat>"                                open chat in UI = mark read (only if asked)
```

## Procedure
1. `health`. If `app_running=False`, run `open -a WhatsApp` through `terminal`, wait ~20 s, rerun. If the newest
   message is hours old, warn that the phone may not be syncing.
2. Choose the scope:
   - unread: `brief`
   - a named day ("today", "yesterday"): `brief --day <day>`. Never use a rolling `--since 24h` for a named day, because it drops
     that day's early hours. Just after midnight "today" is empty: say so and offer `--day yesterday`.
   - a named group family: add `--grep <name>`.
   Always use `--out $TMPDIR/wa.txt` and then `read_file`. If it's over ~40k tokens, read it in chunks. Never summarize text you didn't read.
3. Use `vision_analyze` on a TOP MEDIA image only if its caption or replies don't show whether it carries information (a benchmark,
   a job post). Never use it to describe a joke.
4. Report in this order (skip empty sections):
   - **Do today**: who wants what from you, payments, deadlines, forms, events still upcoming (what / who / chat / time).
   - **For you**: `@YOU` mentions, replies to your messages, DMs. Meta AI answers (type 71) are never DMs or actions.
   - **Crux per chat**: 1-3 substantive bullets (news, decisions, answers, job leads with company and role), most important chat
     first. Noise-only groups get one line. Groups are never skipped: family, Marathi, muted and huge groups all count.
   - **Links worth opening**: a table of FULL URL + a one-line reason, which you choose. Prefer `[read]` links and high-engagement
     ones. Include `[social]` reels only if heavily reacted or discussed. Never recommend Meet/Zoom/Teams links (mention the meeting
     only if it's still upcoming). Skip self-promo. Close with one line on what you skipped.
   - **Top memes**: the script's `gallery=` value (`::preview{file="…/memes.html"}`) alone on its own line. Don't describe the jokes.
     When the user clicks a thumbnail you receive "Show this WhatsApp image: <path>": reply with ONLY `MEDIA:<path>`.
   - **Skipped**: business/promo chats from the `SKIPPED` line. Any of them that is clearly a person: run `read <pk>` first.
5. Sending wishes or replies (approval-gated):
   - Find occasions (birthday, anniversary, congrats, वाढदिवस, शुभेच्छा, अभिनंदन). Note the date ("belated" if past) and check for an existing `Me:` line (never wish twice).
   - Draft in the group's language and naming style (e.g. honorifics like चि./सौ. in Marathi family groups). Show a table of chat / occasion / date / draft and WAIT.
   - Send only the exact approved text, only to the approved chats, one `terminal` call each:
     `timeout 150 python3 $S/wa.py send "Family Group" "<text>" --expect "Family Group (2024)"`
   - Report `ok: True`, or the `why`.
6. Don't mark chats read unless asked.

## Pitfalls
- **No API route for a personal account.** The app's protocol uses on-device keys, unofficial linked-device libraries risk a ban,
  the Business Cloud API can't post to personal groups, and `whatsapp://send` only pre-fills 1:1 chats. Use the UI via `wa.py send`.
- **Unread has no read pointer.** The span is the newest `ZUNREADCOUNT` incoming non-system messages. Ghost counts (community notices,
  chats you already answered) show on an `ignored` line. `ZMESSAGESTATUS` is not an unread flag.
- **Gallery size.** Embed only ~220 px thumbnails with no `<script>`. An 800 KB version with full-size data URIs got truncated by the
  widget and printed its own code as text. Don't use `MEDIA:` for thumbnails: the chat reserves a tall box and leaves a blank gap.
- **Send guards (`wa.py`).** The chat opens via sidebar search; the header must equal `--expect`; the composer must be empty; the
  text is read back before Send; afterwards the message must appear in the DB as `Me:`. Single line only (emoji and Devanagari work).
- **Search-bar quirks.** Target it with `nth: 0`, because a message bubble containing "Search" also matches. Leave search via the
  "Close search" button: Escape closes the open chat, and with search still focused the typing goes into the search box.
- **No scroll fallback when sending.** Scrolling the whole chat list took minutes and looked like a hang.
- **cua-driver hangs.** Its calls occasionally hang. `_run` retries; always wrap `wa.py` in `timeout`.
- **After an interrupted send** the effect is unknown. Check `wa_db.py read <pk> --last 2` and the composer before any retry,
  because a blind retry can double-send.
- **Self-chat.** It's found by searching your own saved name but its header is "You"; use it for send tests.
- **Permission prompt.** `/Applications/Hermes.app` may be only the installer (`com.nousresearch.hermes.setup`). Find the running
  bundle with `pgrep -fl "Hermes.app/Contents/MacOS/Hermes"`, show it with `open -R <path>`, and open the pane with
  `open "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles"`. The user must click + and authenticate;
  never click permission dialogs yourself.
- Voice notes have no transcript, and some types have no text (`[media]`, `[poll]`): say so, don't guess.

## Verification
`python3 $S/wa_db.py list` reports `unread_chats=N` matching the app's Unread chip. For sending, a test to the self-chat
(`wa.py send "<your own name>" "test" --expect You`) returns `ok: True` and shows as `Me: test` in `wa_db.py read You --last 1`.
