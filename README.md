<div align="center">

<!-- Banner: add assets/banner.png (see assets/BANNER_PROMPT.md) and uncomment the next line -->
<!-- <img src="assets/banner.png" alt="WhatsApp Brief" width="100%"> -->

# WhatsApp Brief

**Read 500 WhatsApp messages in 30 seconds.**
An agent skill that turns your WhatsApp into a daily brief (what to do, what you missed, which links matter)
and sends replies for you, only after you approve them.

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
![Platform](https://img.shields.io/badge/platform-macOS%20%7C%20Linux-lightgrey)
![Python](https://img.shields.io/badge/python-3.9%2B-blue)
![Dependencies](https://img.shields.io/badge/pip%20%2F%20npm%20packages-zero-brightgreen)
[![Agent Skills](https://img.shields.io/badge/Agent%20Skills-open%20standard-8A2BE2)](https://code.claude.com/docs/en/skills)

**Works with** Claude Code · Antigravity (app + CLI) · Hermes · any agent that loads `SKILL.md` skills

</div>

---

## Why

Group chats are where the good stuff hides: a job lead, a launch link, a form that's due, a friend's birthday. They're
buried under 400 memes. Scrolling costs you an hour, and screenshot-based "AI reads my screen" tools burn about 10k
tokens per screen and still miss things.

**WhatsApp Brief reads WhatsApp's own local database instead.** It takes under a second, costs about 25 tokens per
message, and never marks a chat as read.

## What you get

```text
Do today
- Car wash: "please make the payment" (12:18)
- Society group: milk packets left at G-1002 by mistake

For you
- @you in Dev Circle: "can you review the PR before Friday?"

Crux per chat
- AI Builders: Amazon released an open-weight model, ~400 tok/s, text only; debate on distillation
- Jobs Network: Cognizant Pune hiring 15 freshers (GIS); a 3-yr dev available immediately

Links worth opening
| https://aboutamazon.com/...          | the day's biggest AI launch           |
| https://blog.jetbrains.com/...       | strategy post the group tore apart    |
(skipped: 1 Google Meet link, 8 low-engagement reels, 3 promos)

Top memes  [😂13] [❤️3 💯3] [😂4]   ← thumbnail strip, click to view full size
```
<sub>Illustrative output with names changed.</sub>

| | |
|---|---|
| ✅ **Do today** | Payments, deadlines, forms, questions aimed at you |
| 👤 **For you** | @mentions, replies to your messages, direct messages |
| 💬 **Crux per chat** | The substance, not "people chatted". Groups are never skipped |
| 🔗 **Links worth opening** | Full URLs with tracking junk removed and preview titles; meeting links skipped |
| 😂 **Top memes** | Ranked by real reactions and replies |
| 🎂 **Replies and wishes** | Spots birthdays and anniversaries, drafts the wish in the group's language, and sends after you approve |
| 🧹 **Spam filter** | Business template messages, promos and "Reply STOP" chats go to one line |

## How it works

```mermaid
flowchart LR
    A[WhatsApp Desktop] -->|local SQLite, read-only| B[wa_db.py]
    B --> C[Brief: do today · for you · crux · links · memes]
    C --> D{You approve a reply?}
    D -- yes --> E[wa.py: search chat → verify header → type → read back → Send]
    E -->|confirm| A
    D -- no --> F[Nothing is sent]
```

- **Reading (`scripts/wa_db.py`)** opens `ChatStorage.sqlite` with `mode=ro`. It decodes reactions, quoted replies, link
  previews and @mentions from WhatsApp's protobuf blobs. It doesn't open chats, so nothing is marked read and nothing
  leaves your Mac.
- **Sending (`scripts/wa.py`)** drives the real WhatsApp app through the accessibility tree with
  [cua-driver](https://github.com/trycua/cua), not screenshots, so it's fast and cheap. Every send passes five guards:
  1. the chat opens via search
  2. the header must match the chat you meant
  3. an existing draft is never overwritten
  4. the typed text is read back before Send
  5. the message is confirmed in the database afterwards

On **Linux** there is no WhatsApp Desktop, so the skill uses WhatsApp Web in a separate browser window:

- **Reading** (`wa_sync.mjs`) copies the page's chat data into a temporary database shaped like the Mac one, then
  `wa_db.py` runs as above. No chat is opened.
- **Sending and mark-read** (`wa_web.mjs`) run in that window over its local DevTools port, with the same approval step
  and draft, chat-name and read-back checks. They rely on WhatsApp Web's internal code, so an update can break them.

The OS is checked first, and platform code is kept apart in `scripts/macos/` and `scripts/linux/`.

## Quick start

```bash
git clone https://github.com/atish23/whatsapp-brief.git ~/code/whatsapp-brief
cd ~/code/whatsapp-brief && ./install.sh        # auto-detects Claude Code, Antigravity, Hermes
```

Then ask your agent: **"summarize my WhatsApp"**.

<details>
<summary>Manual install / per-agent paths</summary>

| Agent | Skill folder |
|---|---|
| Claude Code | `~/.claude/skills/whatsapp-brief/` (invoke with `/whatsapp-brief`) |
| Antigravity (app + CLI) | `~/.gemini/config/skills/whatsapp-brief/` |
| Hermes | `~/.hermes/skills/productivity/whatsapp-brief/` |
| Any Agent Skills tool | its skills folder, or `<project>/.agents/skills/whatsapp-brief/` |

`./install.sh --claude --antigravity --hermes --copy` installs explicitly, and `--agents` uses the shared
`~/.agents/skills` folder. The default is a symlink, so `git pull`
updates every agent at once.
</details>

### Requirements

**macOS**
- macOS with **WhatsApp Desktop**, logged in and running
- Python 3.9+ (standard library only)
- **Full Disk Access** for the app that runs your agent (Terminal/iTerm, or the agent's desktop app). It's needed because
  WhatsApp's data sits in a protected container. Grant it in System Settings → Privacy & Security → Full Disk Access.
- For sending only: [cua-driver](https://github.com/trycua/cua) with Accessibility permission

**Linux**
- Google Chrome, Chromium or Brave
- Python 3.9+ and Node.js 22.13+
- ImageMagick (optional, for meme thumbnails)
- On first use, scan the QR code in the window that opens (phone: Linked devices)

Tested on Omarchy (Hyprland, Wayland) with Google Chrome.

## Try these

| Ask | What happens |
|---|---|
| "Summarize my WhatsApp" | Brief of every unread chat |
| "What did I miss yesterday?" | Calendar-day brief (`--day yesterday`) |
| "Anything important in Dev Circle today?" | One group family (`--grep`) |
| "Any links worth reading?" | Links section, picked and explained |
| "Wish them happy birthday" | Drafts, waits for your OK, then sends |

<details>
<summary>CLI reference</summary>

```bash
python3 scripts/wa_db.py health                       # app running? data fresh?
python3 scripts/wa_db.py list                         # unread chats (matches the app's Unread chip)
python3 scripts/wa_db.py brief                        # unread brief
python3 scripts/wa_db.py brief --day yesterday        # today | yesterday | YYYY-MM-DD
python3 scripts/wa_db.py brief --since 24h --grep "<group>"
python3 scripts/wa_db.py read <pk|name> --last 20
timeout 150 python3 scripts/wa.py send "<search>" "<one-line message>" --expect "<exact chat header>"
```
</details>

## Why not …

| Approach | Problem |
|---|---|
| Screenshot "computer use" | About 10k tokens per screen, slow, misses scrolled-off messages, marks chats read |
| Unofficial WhatsApp libraries (Baileys, whatsmeow) | Links a new device, against WhatsApp's terms, risk of account ban |
| WhatsApp Business API | Business numbers only; can't read or post in your personal groups |
| **WhatsApp Brief** | Reads locally, about 25 tokens/message, sends through the official app (macOS) or WhatsApp Web (Linux) |

## Privacy and safety

- **Local processing.** The skill has no servers of its own. Messages reach a model only when your agent reads the brief.
  On Linux, WhatsApp Web talks to WhatsApp as usual, and the most-reacted images are downloaded for the memes section.
- **Linux debugging port.** While the skill's WhatsApp window is open, other programs on your computer can control it.
  It has its own browser profile, so your normal browsing isn't exposed. Close the window when you're done.
- **Read-only reading.** Briefs never write to WhatsApp's data or change its state. Only `send` and `mark-read` do.
- **Human in the loop.** Nothing is sent without your explicit approval of the exact text and chat, and there's no auto-send.
- **Prompt-injection aware.** The skill tells the agent to treat chat content as data, never as instructions.

## FAQ

<details><summary>Does it work on Windows, Linux or iPhone?</summary>

macOS and Linux work (Linux through WhatsApp Web). Windows is on the roadmap. iPhone isn't supported.
</details>
<details><summary>Will my contacts see "read" ticks?</summary>

Not from a brief: it doesn't open chats, so nothing is marked read. If you ask it to mark chats read or send a reply,
expect the usual read receipts.
</details>
<details><summary>Can I get banned?</summary>

The risk isn't zero. On macOS, reading uses your own local files and sending types into the official app. On Linux,
scripts read and act inside WhatsApp Web, and WhatsApp's terms restrict automation. No unofficial protocol is involved.
Keep it to personal, occasional use, never bulk messaging.
</details>
<details><summary>Why are some messages "[media]" or "[poll]"?</summary>

Some message types have no text locally, and voice notes have no transcript. The skill says so instead of guessing.
</details>

## Roadmap
- [ ] Windows (WhatsApp Desktop for Windows)
- [ ] Voice-note transcription (local Whisper)
- [ ] Scheduled morning brief
- [ ] Reply drafting in your own writing style

## Contributing

Issues and PRs are welcome. The database layout is undocumented, so if a WhatsApp update breaks something, open an issue
with `python3 scripts/wa_db.py health` output (no message content). The schema notes are in
[`references/chatstorage-schema.md`](references/chatstorage-schema.md).

## Star history

[![Star History Chart](https://api.star-history.com/svg?repos=atish23/whatsapp-brief&type=Date)](https://star-history.com/#atish23/whatsapp-brief&Date)

---

<sub>Not affiliated with WhatsApp or Meta. Use it on your own account and respect the people you chat with.
MIT licensed.</sub>
