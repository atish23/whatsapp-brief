# UI driving (scripts/wa.py + cua-driver CLI)

Use it to SEND approved messages, to MARK chats read, or if ChatStorage.sqlite is unreadable. Opening a chat in the UI marks it read.

```
python3 wa.py list                # Unread chip vs rows (cross-check of `wa_db.py list`), saves unread_snapshot.json
python3 wa.py skip "<chat>"       # open chat == mark read
python3 wa.py read "<chat>" N     # open (verifies header), scroll back N messages (marks read)
python3 wa.py read-open           # unread part of the currently open chat
python3 wa.py send "<search text>" "<text>" --expect "<header>"   # approved messages only (see SKILL.md, step 4)
```

## Opening chats and sending (verified)
- Open chats through sidebar search, not by scrolling: click statictext `Search` with `nth: 0` (id `TokenizedSearchBar_TextView`;
  any visible message bubble containing the word "Search" also matches, which makes the step fail as ambiguous),
  cmd+a, `type_text` the name, then click the result button (id `ChatListSearchView_Chat…`) and poll the header for up to 8 s.
  Scrolling the virtualized list to find a chat costs dozens of CLI calls and took minutes on a long list.
- Leave search with the `Close search` button (id `TokenizedSearchBar_DeleteButton`). Escape closes the open chat. Clearing the
  search text with cmd+a/delete leaves keyboard focus in search, so the next `type_text` lands in the search box, not the composer.
- Composer: `AXTextArea` `Compose message` (id `ChatBar_ComposerTextView`); its value is the typed text, so read it back before
  sending. A `Send` button (id `ChatBar_SendButton`) appears once there's text. Batch steps allowed in `run_steps`: click,
  double_click, right_click, set_value, type_text, press_key, hotkey, scroll, drag, move_cursor.
- The header regex must allow parentheses in group names: `Messages in chat with (.*?)\)\s*(?:\[|$)` (a lazy match up to the
  first `)` truncates `Family Group (2024)`).
- Self-chat: search "<own name>", but the header reads "You". Use it for end-to-end send tests.
- A single cua-driver call can hang. `_run` uses a 30 s timeout with retries; wrap every `wa.py` invocation in `timeout 150` so a
  hang can't stall the whole turn.

## Verified UI facts
- Drive the app through the `cua-driver` CLI (accessibility tree), not screenshot-based computer use: a screenshot capture costs
  ~10k tokens and vision gets rate-limited. Install: see https://github.com/trycua/cua. It needs Accessibility permission.
- `cua-driver call get_window_state` returns `tree_markdown`. Chat rows: `Message from <sender>, <text>, <time>, Received in <chat>`.
- Each CLI call is a separate process: element tokens don't survive, and `scroll`/`click` outside `run_steps` fail with
  `window_never_read`. Use ONE `run_steps` call per action, targeting by role + name (a case-insensitive substring; multiple matches => the step fails).
- Filter chips: press `All`, then `"Unread, "` (with the comma). The toggle refreshes; otherwise chats you just opened linger.
- The chat list is virtualized (~11 rows). Scroll by targeting a rendered row (`role: button`, amount 3). The Unread chip is in the
  tree only at the top of the list; `(Unread)` with no number = 0.
- Bubbles: `AXStaticText` id `WAMessageBubbleTableViewCell` (role `statictext`). Full text, only rendered bubbles.
- Header check: `Messages in chat with <name>`. ALWAYS verify after an open: a bulk loop once opened the wrong chat and recorded
  one chat's content under many names.
- Read community sub-groups: sidebar heading `Communities` -> community (statictext) -> button containing `Received in <group>`,
  then poll the header for ~8 s.
- Custom row actions (`read`, `archive`) aren't accepted by click. Marking read == opening.
- "Syncing paused. Open WhatsApp on your phone" = recent messages missing locally (true for the DB too).
- Never type in the compose box except through `wa.py send` with user-approved text. Never tap Block/Continue/links in business chats.
- Kill stuck runs by PID, never with broad patterns like `pkill -f "python3 -"` (that can hit your agent's own processes).
  Avoid pixel coordinates (window size changes).
- Split the tree into items before regexing (labels contain newlines).
