#!/usr/bin/env python3
"""WhatsApp desktop unread helper (macOS, cua-driver CLI). See SKILL.md for the workflow.

READ-ONLY:  list            all unread chats (All -> "Unread, " refresh, scroll whole list), saved to unread_snapshot.json
            read-open       unread messages of the chat that is currently open
STATE-CHANGING (marks a chat read):  read "<chat>" [N]   open chat, scroll back N messages, print them
                                      skip "<chat>"       open chat WITHOUT reading it (only for business spam)
SENDING:    send "<chat>" "<text>" [--expect "<header>"]   ONLY after the user approved the exact text and chat.
NEVER open a chat to "mark it read" before you have read it: WhatsApp then forgets where the unread part started.
"""
import json, os, re, subprocess, sys, time


def linux_main():
    """Linux: same `send` and `mark-read` commands, done in the WhatsApp Web window by wa_web.mjs."""
    here = os.path.dirname(os.path.realpath(__file__))
    a = sys.argv[1:]

    def web(*args):
        r = subprocess.run(["node", os.path.join(here, "wa_web.mjs"), *args], capture_output=True, text=True, timeout=140)
        if r.returncode:
            sys.exit(r.stderr.strip() or "wa_web failed")
        return json.loads(r.stdout)

    if a[:1] == ["send"] and len(a) >= 3:
        expect = a[a.index("--expect") + 1] if "--expect" in a else a[1]
        print(web("send", a[1], a[2], expect))
    elif a[:1] == ["mark-read"]:
        sys.path.insert(0, here)
        import wa_db
        out = subprocess.run([sys.executable, os.path.join(here, "wa_db.py"), "readable"], capture_output=True, text=True)
        if out.returncode:
            sys.exit(out.stderr.strip())
        r = json.loads(out.stdout)
        if r.get("error") or not r.get("ok"):
            res = {"marked": [], "skipped": r.get("skip", []), "note": r.get("error") or "nothing safe to mark"}
        elif "--dry" in a:
            res = {"would_mark": [c["name"] for c in r["ok"]], "skipped": r["skip"]}
        else:
            con = wa_db.db()
            for c in r["ok"]:
                c["jid"] = con.execute("select ZCONTACTJID from ZWACHATSESSION where Z_PK=?", (c["pk"],)).fetchone()[0]
            res = {**web("mark-read", json.dumps(r["ok"])), "skipped": r["skip"]}
        print(json.dumps(res, ensure_ascii=False))
    else:
        sys.exit('on Linux: wa.py send "<chat>" "<one-line text>" [--expect "<header>"] | wa.py mark-read [--dry]')


if sys.platform != "darwin":
    linux_main()
    sys.exit()

APP = "WhatsApp"
LRM = "\u200e"
SNAP = "unread_snapshot.json"


# ------------------------------------------------------------------ plumbing
SOCK = os.path.expanduser("~/Library/Caches/cua-driver/cua-driver.sock")


def _run(*a, timeout=90):
    out = subprocess.run(["cua-driver", *a], capture_output=True, text=True, timeout=timeout)
    if "daemon is not running" in out.stdout + out.stderr:  # the daemon dies with the shell that started it
        subprocess.Popen(["cua-driver", "serve", "--socket", SOCK], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        time.sleep(3)
        out = subprocess.run(["cua-driver", *a], capture_output=True, text=True, timeout=timeout)
    return out.stdout


def _js(out):
    i = out.find("{")
    try:
        return json.loads(out[i:])
    except Exception:
        return {"raw": out[:1000]}


def find_window():
    """pid + window_id of the WhatsApp window (both change on every app restart). Launches the app if needed."""
    apps = _js(_run("call", "list_apps"))
    pid = None
    for a in apps.get("apps", []):
        if "whatsapp" in (a.get("name", "") + a.get("bundle_id", "")).lower() and a.get("running"):
            pid = a.get("pid")
    if pid is None:
        _run("call", "launch_app", json.dumps({"name": APP}))
        time.sleep(3)
        return find_window()
    wins = _js(_run("call", "list_windows", json.dumps({"pid": pid})))
    ws = [w for w in wins.get("windows", []) if w.get("layer", 0) == 0] or wins.get("windows", [])
    ws.sort(key=lambda w: -(w.get("bounds", {}).get("width", 0) * w.get("bounds", {}).get("height", 0)))
    return pid, ws[0]["window_id"]


def state():
    pid, wid = find_window()
    return _js(_run("call", "get_window_state", json.dumps({"pid": pid, "window_id": wid})))


def _steps(st):
    """One run_steps call. Targets elements BY NAME (tokens do not survive between CLI calls). No `observe`."""
    return _js(_run("call", "run_steps", json.dumps({"app": APP, "steps": st})))


def _clean(s):
    return s.replace(LRM, "").strip()


def _items(tree):
    # Labels contain newlines; split the tree into items first or regexes bleed across rows.
    starts = [m.start() for m in re.finditer(r"^ *- (?:\[\d+\] )?AX\w+", tree, re.M)] + [len(tree)]
    return [tree[a:b] for a, b in zip(starts, starts[1:])]


def _chat_items(tree):
    return [i for i in _items(tree) if "Double tap to open chat" in i and 'AXButton = "' in i.split("\n", 1)[0]]


# ------------------------------------------------------------------ chat list
def _parse_row(item):
    head = item[: item.rfind(" [help=")] if " [help=" in item else item.rstrip()
    m = re.match(r'^ *- \[\d+\] AXButton = "(.*)" \((.*)\)$', head, re.S)
    if not m:
        return None
    value, desc = _clean(m.group(1)), _clean(m.group(2))
    um = re.search(r"(\d+) unread messages?", desc)
    parts = [p.strip() for p in (desc[: um.start()] if um else desc).rstrip(", ").split(", ")]
    community, chat = (parts[0], ", ".join(parts[1:])) if len(parts) > 1 else ("", parts[0])
    return {"chat": chat, "community": community, "unread": int(um.group(1)) if um else 0,
            "muted": "Muted" in value, "preview": value[:300]}


def unread_rows(tree=None):
    """Unread rows currently RENDERED (the list is virtualized: use all_unread_rows() for the whole list)."""
    tree = tree or state()["tree_markdown"]
    rows = [_parse_row(i) for i in _chat_items(tree)]
    return [r for r in rows if r and r["unread"]]


def chip(tree=None):
    """Number on the Unread chip (None if the chip is scrolled out of the rendered part of the list)."""
    tree = tree or state()["tree_markdown"]
    m = re.search(r"\(\u200e?Unread(?:, \u200e?(\d+) unread chats?)?\)", tree)
    if not m:
        return None
    return int(m.group(1)) if m.group(1) else 0  # "(Unread)" with no number == zero unread chats


def scroll_list(direction="down", amount=3):
    """Wheel-scroll the chat list, anchored on the first rendered chat row (list group itself is not addressable)."""
    its = _chat_items(state()["tree_markdown"])
    row = _parse_row(its[0]) if its else None
    if not row:
        return {}
    anchor = row["chat"]
    return _steps([{"scroll": {"role": "button", "name": anchor, "direction": direction, "amount": amount}}])


def show_unread_view():
    """Top of list -> press All -> press "Unread, " (the comma matters: plain "Unread" matches many elements and fails).
    Toggling All->Unread refreshes the filter; otherwise chats you just opened linger in the Unread view."""
    for _ in range(8):
        if "ChatListFilterAction_Unread" in state()["tree_markdown"]:
            break
        scroll_list("up", 30); time.sleep(0.8)
    _steps([{"click": {"role": "button", "name": "All"}}]); time.sleep(1.2)
    _steps([{"click": {"role": "button", "name": "Unread, "}}]); time.sleep(1.5)
    return chip()


def all_unread_rows(max_pages=40):
    """EVERY unread chat: refresh the Unread view, then scroll down until the rendered rows stop changing.
    Returns (rows, chip_count_at_top). len(rows) must equal chip_count; if not, scroll again / investigate."""
    top = show_unread_view()
    seen, order, prev = {}, [], None
    for _ in range(max_pages):
        t = state()["tree_markdown"]
        for r in unread_rows(t):
            k = (r["community"], r["chat"])
            if k not in seen:
                seen[k] = r
                order.append(k)
        sig = tuple(_parse_row(i)["chat"] for i in _chat_items(t) if _parse_row(i))
        if sig == prev:
            break
        prev = sig
        scroll_list("down", 3); time.sleep(0.9)
    rows = [seen[k] for k in order]
    json.dump({"chip": top, "rows": rows}, open(SNAP, "w"), ensure_ascii=False, indent=1)
    return rows, top


# ------------------------------------------------------------------ opening a chat
def header(tree=None):
    tree = tree or state()["tree_markdown"]
    m = re.search(r"Messages in chat with (.*?)\)\s*(?:\[|$)", tree, re.M)
    return _clean(m.group(1)) if m else None


def open_chat_search(name, timeout=12):
    """Fast path: type `name` into the sidebar Search field, click the matching result, poll the header.
    A few CLI calls instead of scrolling the whole list (scrolling took minutes on a long list). Search is cleared after."""
    # With the Unread filter on, search only covers unread chats ("Search unread chats"): switch to All first.
    if "ChatListFilterAction_All" in state()["tree_markdown"]:
        _steps([{"click": {"role": "button", "name": "All", "nth": 0}}]); time.sleep(0.8)
    # nth 0 = the sidebar search bar (a message bubble containing the word "Search" also matches the name)
    r = _steps([{"click": {"role": "statictext", "name": "Search", "nth": 0}}, {"hotkey": {"keys": ["cmd", "a"]}},
                {"type_text": {"text": name}}])
    if not r.get("ok"):
        return None
    time.sleep(1.5)
    t = state()["tree_markdown"]
    hits = [i for i in _items(t) if "ChatListSearchView_Chat" in i and name.lower() in i.lower()]
    h = None
    if hits:
        m = re.search(r'\) \((.*?)\) \[id=ChatListSearchView', hits[0].split("\n")[-1] if False else hits[0], re.S)
        label = _clean(m.group(1)) if m else name
        _steps([{"click": {"role": "button", "name": label, "nth": 0}}])  # nth 0: a chat + a message hit can both match
        end = time.time() + timeout
        while time.time() < end:
            time.sleep(1)
            h = header()
            if h and name.lower() in h.lower():
                break
    # Leave search mode with its own "Close search" button: NOT Escape (closes the chat) and NOT cmd+a/delete
    # (search keeps keyboard focus, so later typing lands in the search box instead of the composer).
    _steps([{"click": {"role": "button", "name": "Close search"}}])
    time.sleep(0.8)
    h = header() or h
    return h


def open_chat(name, anywhere=False, max_pages=40):
    """Search route only by default. The old scroll-the-whole-list fallback took minutes and looked like a hang;
    use anywhere=True only for read-only debugging."""
    h = open_chat_search(name)
    if (h and name.lower() in h.lower()) or not anywhere:
        return h
    """Open chat `name` (substring of its name). Marks it read. Returns the header actually shown: CALLER MUST
    CHECK it matches. In the Unread view a read chat is not listed, so anywhere=True switches to All and scrolls.
    NOTE: read community sub-groups are folded into the community entry in All and will NOT be found (returns None)."""
    t = state()["tree_markdown"]
    if not any(name in i for i in _chat_items(t)) and anywhere:
        for _ in range(8):
            if "ChatListFilterAction_All" in state()["tree_markdown"]:
                break
            scroll_list("up", 30); time.sleep(0.8)
        _steps([{"click": {"role": "button", "name": "All"}}]); time.sleep(1.2)
        scroll_list("up", 30); time.sleep(0.8)
        for _ in range(max_pages):
            if any(name in i for i in _chat_items(state()["tree_markdown"])):
                break
            scroll_list("down", 3); time.sleep(0.8)
        else:
            return None
    _steps([{"click": {"role": "button", "name": name}}])
    for _ in range(8):  # chats can take >2 s to load; an early None header doesn't mean the click failed
        time.sleep(1)
        h = header()
        if h:
            return h
    return None


# ------------------------------------------------------------------ reading a chat
def _bubbles(tree):
    body = tree[tree.find("Messages in chat with"):] if "Messages in chat with" in tree else tree
    out = []
    for item in _items(body):
        if "WAMessageBubbleTableViewCell" not in item:
            continue
        cut = item.rfind(" [id=WAMessageBubbleTableViewCell")
        m = re.match(r"^ *- \[\d+\] AXStaticText \((.*)\)$", item[:cut], re.S)
        if m:
            out.append(_clean(m.group(1)))
    return out


def read_back(n, max_scrolls=80, notch=3):
    """Last ~n messages of the OPEN chat, oldest first. Jumps to the newest message, then wheel-scrolls up in small
    notches, merging with overlap checks (if a notch skips past the overlap it scrolls back and halves the notch)."""
    if "Go to most recent message" in state()["tree_markdown"]:
        _steps([{"click": {"role": "button", "name": "Go to most recent message"}}]); time.sleep(1.2)
    known = _bubbles(state()["tree_markdown"])
    stale = 0
    for _ in range(max_scrolls):
        if len(known) >= n or not known:
            break
        _steps([{"scroll": {"role": "statictext", "name": known[0][:40], "direction": "up", "amount": notch}}])
        time.sleep(0.9)
        cur = _bubbles(state()["tree_markdown"])
        ks = set(known)
        idx = next((i for i, x in enumerate(cur) if x in ks), None)
        if idx is None:
            if cur:
                _steps([{"scroll": {"role": "statictext", "name": cur[-1][:40], "direction": "down", "amount": notch}}])
            notch = max(1, notch // 2)
            stale += 1
            if stale >= 4:
                break
            continue
        fresh = cur[:idx]
        if fresh:
            known, stale = fresh + known, 0
        else:
            stale += 1
            if stale >= 3:
                break  # reached the start of the history
    return known[-n:] if n else known


def read_open_chat(only_unread=True, tree=None):
    """Unread part of the open chat as rendered (after the '<N> unread messages' heading). Short chats only."""
    tree = tree or state()["tree_markdown"]
    body = tree[tree.find("Messages in chat with"):] if "Messages in chat with" in tree else tree
    msgs, mark, found = [], 0, False
    for item in _items(body):
        if re.match(r"^ *- \[\d+\] AXHeading \(.?\d+ unread messages?\)", item):
            mark, found = len(msgs), True
            continue
        if "WAMessageBubbleTableViewCell" in item:
            cut = item.rfind(" [id=WAMessageBubbleTableViewCell")
            m = re.match(r"^ *- \[\d+\] AXStaticText \((.*)\)$", item[:cut], re.S)
            if m:
                msgs.append(_clean(m.group(1)))
    return msgs[mark:] if (only_unread and found) else msgs


def read_chat(name, n):
    """Open `name`, VERIFY the header, then read back n messages. Returns {'header','ok','msgs'}.
    ok is False (and msgs empty) if the wrong chat opened -- never use data when ok is False."""
    h = open_chat(name)
    ok = bool(h) and name.lower() in h.lower()
    return {"header": h, "ok": ok, "msgs": read_back(n) if ok else []}


# ------------------------------------------------------------------ sending (ONLY after the user approved the exact text)
def _compose(tree=None):
    tree = tree or state()["tree_markdown"]
    for it in _items(tree):
        if "ChatBar_ComposerTextView" in it:
            m = re.match(r'^ *- \[\d+\] AXTextArea = "(.*)" \(', it, re.S)
            return _clean(m.group(1)) if m else ""
    return None


def send(name, text, expect=None):
    """Send `text` to chat `name`. Guards: header must equal `expect` (default: name), the composer must be empty
    (never clobber the user's draft), the typed text is read back before Send, and the DB must show the message after.
    Single line only (Return/newline would send early)."""
    import subprocess as sp
    expect = (expect or name).lower()
    if "\n" in text:
        return {"ok": False, "why": "multi-line text not supported; send one line"}
    h = header()
    if not h or h.lower() != expect:
        h = open_chat(name)
    if not h or h.lower() != expect:
        return {"ok": False, "why": f"header {h!r} != expected {expect!r}; nothing typed"}
    if _compose():
        return {"ok": False, "why": "composer already has a draft; not touching it"}
    _steps([{"click": {"role": "textarea", "name": "Compose message"}}, {"type_text": {"text": text}}])
    time.sleep(0.8)
    got = _compose()
    if got != text or header().lower() != expect:
        _steps([{"hotkey": {"keys": ["cmd", "a"]}}, {"press_key": {"key": "delete"}}])
        return {"ok": False, "why": f"read-back mismatch {got!r}; cleared, NOT sent"}
    _steps([{"click": {"role": "button", "name": "Send"}}])
    for _ in range(10):
        time.sleep(1)
        out = sp.run(["python3", __file__.replace("wa.py", "wa_db.py"), "read", h, "--last", "3"], capture_output=True, text=True).stdout
        if "Me: " + text[:60] in out.replace("\n", " ") or text[:60] in out:
            return {"ok": True, "chat": h, "sent": text}
    return {"ok": False, "why": "Send pressed but message not seen in DB within 10 s; check the app"}


# ------------------------------------------------------------------ mark read (after the user got the brief)
def _db(*args):
    import subprocess as sp
    out = sp.run(["python3", __file__.replace("wa.py", "wa_db.py"), *args], capture_output=True, text=True).stdout
    return json.loads(out[out.find("{"):] or "{}")


def _row_desc(item):
    head = item.split("\n", 1)[0]
    m = re.search(r'" \((.*?)\) \[help=', head) or re.search(r'" \((.*?)\)\s*$', head)
    return _clean(m.group(1)).lower() if m else ""


SELECT_JS = r"""
const NAMES = %s;   // [] = press "Read all" (every unread chat is covered by the brief)
const clean = s => (s || "").replace(/[\u200e\u2068\u2069]/g, "").trim();
const app = await cua.getApp("WhatsApp");
const st = await app.getState();
const exact = async (role, label) => (await app.query({role, name: label})).filter(e => clean(e.label) === label);
const [more] = await exact("button", "More");          // the "..." left of the "Chats" heading (TabBarButton_More)
if (!more) return {ok: false, why: "no More button"};
await cua.call("click", {element_token: more.element_token});
await cua.sleep(800);
const [sel] = await exact("menuitem", "Select chats");
if (!sel) return {ok: false, why: "no Select chats item"};
// menu items of a popup can only be picked in foreground mode (WhatsApp is fronted for a moment)
await cua.call("click", {element_token: sel.element_token, delivery_mode: "foreground", window_id: st.window_id});
await cua.sleep(1000);
const done = async () => { const [d] = await exact("button", "Done"); if (d) await cua.call("click", {element_token: d.element_token}); };
let btn;
if (NAMES.length === 0) {
  [btn] = await exact("button", "Read all");
} else {
  for (const n of NAMES) {
    const rows = (await app.query({role: "button", name: n})).filter(e => clean(e.label).toLowerCase().includes(n.toLowerCase()));
    if (rows.length !== 1) { await done(); return {ok: false, why: "row not unique/visible: " + n}; }
    await cua.call("click", {element_token: rows[0].element_token});
    await cua.sleep(300);
  }
  [btn] = await exact("button", "Read");
}
if (!btn || !btn.enabled) { await done(); return {ok: false, why: "Read button missing/disabled"}; }
await cua.call("click", {element_token: btn.element_token});
await cua.sleep(1200);
await done();   // Read/Read all normally leaves selection mode by itself
return {ok: true, mode: NAMES.length ? "selected" : "read all"};
"""


def _select_read(names):
    """Unread view -> More (...) -> Select chats -> select `names` -> Read  (names=[] -> Read all). One run_script call."""
    out = _run("call", "run_script", json.dumps({"script": SELECT_JS % json.dumps(names, ensure_ascii=False),
                                                 "timeout_ms": 60000}), timeout=90)
    d = _js(out)
    return d.get("value") or {"ok": False, "why": (d.get("error") or {}).get("message", "run_script failed")[:200]}


def mark_read(dry=False):
    """Mark read every unread chat whose whole unread span was in the last brief (`wa_db.py readable`), using
    WhatsApp's own multi-select: Unread tab -> More (...) -> Select chats -> Read all (if the brief covered every
    unread chat) or tick just those rows -> Read. No chat is opened. Fallback: open each chat via search, then
    Chat > Close Chat. Verifies via the DB."""
    r = _db("readable")
    if r.get("error") or not r.get("ok"):
        return {"marked": [], "skipped": r.get("skip", []), "note": r.get("error") or "nothing safe to mark"}
    ok = r["ok"]
    chip_n = show_unread_view()
    if dry:
        return {"would_mark": [c["name"] for c in ok], "skipped": r["skip"], "unread_chip": chip_n,
                "mode": "read all" if chip_n == len(ok) and not r["skip"] else "select"}
    if not chip_n:
        return {"marked": [], "skipped": r["skip"], "note": "Unread chip is 0 in the app"}
    use_all = chip_n == len(ok) and not r["skip"]
    res = _select_read([] if use_all else [c["name"] for c in ok])
    time.sleep(2)
    left = [c for c in ok if c["pk"] in {x["pk"] for x in _db("readable").get("ok", [])}]
    if left:  # fallback: opening a chat also marks it read
        for c in left:
            open_chat_search(c["name"])
        pid, wid = find_window()
        _run("call", "invoke_menu", json.dumps({"pid": pid, "window_id": wid, "path": [LRM + "Chat", LRM + "Close Chat"]}))
        time.sleep(2.5)
        left = [c for c in ok if c["pk"] in {x["pk"] for x in _db("readable").get("ok", [])}]
    return {"marked": [c["name"] for c in ok if c not in left], "failed": [c["name"] for c in left],
            "mode": res.get("mode") if res.get("ok") else "fallback (" + res.get("why", "") + ")", "skipped": r["skip"]}


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    if cmd == "list":
        rows, top = all_unread_rows()
        print(f"chip={top} rows={len(rows)} messages={sum(r['unread'] for r in rows)}" + ("" if top == len(rows) else "  <-- MISMATCH, rescan"))
        for r in rows:
            print(f"{r['unread']:>3} | {r['community'][:14]:14} | {r['chat'][:38]:38} | {'M' if r['muted'] else ' '} | {r['preview'][:90]!r}")
    elif cmd == "read-open":
        print("\n".join("- " + m[:1500] for m in read_open_chat()))
    elif cmd == "read":
        r = read_chat(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 10)
        print("header:", r["header"], "ok:", r["ok"])
        print("\n".join("- " + m[:1500] for m in r["msgs"]))
    elif cmd == "send":  # wa.py send "<chat>" "<one-line text>" [--expect "<exact header>"]
        exp = sys.argv[sys.argv.index("--expect") + 1] if "--expect" in sys.argv else None
        print(send(sys.argv[2], sys.argv[3], exp))
    elif cmd == "mark-read":  # after the brief was delivered; --dry lists what would be marked
        print(json.dumps(mark_read("--dry" in sys.argv), ensure_ascii=False))
    elif cmd == "skip":
        print("opened:", open_chat(sys.argv[2]))
