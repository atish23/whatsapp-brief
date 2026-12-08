#!/usr/bin/env python3
"""WhatsApp unread reader -- straight from a local DB, READ-ONLY.

macOS reads the desktop app's own database. Linux has no desktop app: wa_sync.mjs first copies WhatsApp Web's
data into a database of the same shape (in $XDG_RUNTIME_DIR, cleared at logout), then everything below is shared.

Never opens a chat, never marks anything read, no UI, no screenshots. Token-lean output.

  wa_db.py health                      app running? newest message time? (stale DB => phone not syncing)
  wa_db.py list [--all-types]          unread chats: pk, count, flags, last-message preview (1 line each)
  wa_db.py digest [opts]               EVERY unread non-spam chat's unread messages, compact (main command)
  wa_db.py read <pk|name> [opts]       one chat's unread messages (or --last N / --since 6h)
  wa_db.py since <6h|2d> [opts]        all chats' messages in a time window (after things were marked read)
  wa_db.py brief [--since 24h] [opts]  BEST: FOR-YOU (mentions/replies/DMs) + LINKS + TOP MEDIA + transcripts
                                       (scope = unread by default; --no-transcript for sections only)

opts: --ctx K (context msgs before first unread, default 2)  --clip C (chars/msg, default 400)
      --max M (msgs/chat, newest kept, default 250)  --include-spam  --out FILE (write instead of print)
      --grep TEXT (only chats whose name contains TEXT, e.g. `since 1d --grep <name>`)

Flags in `list`: G group, C community announcements, M muted, A archived, $ business/template (likely spam).
Unread boundary = the newest ZUNREADCOUNT incoming *countable* messages (WhatsApp stores a count, not a
pointer). System events (type 6/10/59) don't count. If the app is not running / not syncing, the DB is stale.
"""
import json, os, re, plistlib, sqlite3, subprocess, sys, time
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
from datetime import datetime, timedelta

LINUX = sys.platform.startswith("linux")
if LINUX:
    os.umask(0o077)  # everything written here is private chat content
    BASE = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or os.path.expanduser("~/.cache"), "whatsapp-brief")
else:
    BASE = os.path.expanduser("~/Library/Group Containers/group.net.whatsapp.WhatsApp.shared")
EPOCH = 978307200  # Core Data epoch (2001-01-01)
SYSTEM = {6, 10, 58, 59}  # group events, calls, misc system rows: never counted as unread
TEMPLATE = {32, 41, 42, 43}  # business template messages (buttons/headers) -> spam signal
MEDIA = {1: "image", 2: "video", 3: "audio", 4: "contact", 5: "location", 8: "doc", 11: "gif", 13: "gif",
         14: "deleted", 15: "sticker", 19: "media", 20: "view-once", 46: "poll", 66: "album", 71: "AI"}
SPAM_RX = re.compile(r"reply\s+stop|unsubscribe|opt[- ]?out|t&c|terms apply|use code|cashback|% off|"
                     r"limited (time|period)|pre-?approved|loan (offer|approved)|credit limit|lifetime[- ]free|"
                     r"book now|shop now|claim (now|your)|offer (valid|ends)", re.I)
URL_RX = re.compile(r"https?://[^\s<>\"'）)\]]+")
TRACKING = re.compile(r"^(utm_.*|si|igsh|igshid|hvrq|fbclid|gclid|ref|ref_src|s|t|feature|share_id|rcm|trk|lipi|mibextid)$", re.I)
MEETING_RX = re.compile(r"meet\.google|zoom\.us|teams\.microsoft|teams\.live|webex|calendly|whereby", re.I)
SOCIAL_RX = re.compile(r"instagram\.com|youtube\.com/shorts|facebook\.com|fb\.watch|tiktok|x\.com|twitter\.com|threads\.net|share\.google", re.I)


def db(name="ChatStorage.sqlite"):
    p = os.path.join(BASE, name)
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=5)  # NOT immutable: must see the WAL
    con.row_factory = sqlite3.Row
    return con


def sync(since=None, chat=None, last=0):
    """Linux only: refresh the mirror database from WhatsApp Web (opens its window if needed)."""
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


def day_start(day):
    """today | yesterday | YYYY-MM-DD -> local midnight."""
    base = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    return base if day == "today" else base - timedelta(days=1) if day == "yesterday" else datetime.strptime(day, "%Y-%m-%d")


def shrink(src, dst, px, quality):
    cmd = (["magick", src, "-thumbnail", f"{px}x{px}>", "-quality", str(quality), dst] if LINUX else
           ["sips", "-Z", str(px), "-s", "format", "jpeg", "-s", "formatOptions", str(quality), src, "--out", dst])
    try:
        subprocess.run(cmd, capture_output=True)
    except FileNotFoundError:
        pass  # no resizer: callers fall back to the original file


def ts(x):
    return datetime.fromtimestamp((x or 0) + EPOCH)


# ------------------------------------------------------------------ names
_NAMES = None


def names():
    """jid/lid -> best display name: address book full name > business name > ~pushname."""
    global _NAMES
    if _NAMES is not None:
        return _NAMES
    n = {}
    try:
        for r in db().execute("select ZJID, ZPUSHNAME from ZWAPROFILEPUSHNAME where ZPUSHNAME is not null"):
            n[r[0]] = "~" + clean(r[1])
    except Exception:
        pass
    try:
        c = db("ContactsV2.sqlite")
        for r in c.execute("select ZFULLNAME, ZBUSINESSNAME, ZWHATSAPPID, ZLID, ZPHONENUMBER from ZWAADDRESSBOOKCONTACT"):
            nm = r["ZFULLNAME"] or r["ZBUSINESSNAME"]
            if not nm:
                continue
            nm = clean(nm)
            for k in (r["ZWHATSAPPID"], r["ZLID"]):
                if k:
                    n[k if "@" in k else k + "@s.whatsapp.net"] = nm
                    n[k.split("@")[0]] = nm
    except Exception:
        pass
    _NAMES = n
    return n


def clean(x):
    return re.sub(r"[\u200e\u200f\u202a-\u202e]", "", (x or "")).replace("\xa0", " ").strip()


def who(jid):
    if not jid:
        return "?"
    n = names()
    return n.get(jid) or n.get(jid.split("@")[0]) or "+" + jid.split("@")[0][-10:]


_ME = None


def me_ids():
    """My own JID digits: phone (prefs plist OwnJabberID) + LID (ContactsV2 row of my own number). Used for @mentions."""
    global _ME
    if _ME is None:
        _ME = set()
        try:
            pl = plistlib.load(open(os.path.join(BASE, "Library/Preferences/group.net.whatsapp.WhatsApp.shared.plist"), "rb"))
            phone = (pl.get("OwnJabberID") or pl.get("LastOwnJabberID") or "").split("@")[0]
            if phone:
                _ME.add(phone)
                r = db("ContactsV2.sqlite").execute("select ZLID from ZWAADDRESSBOOKCONTACT where ZWHATSAPPID like ?", (phone + "%",)).fetchone()
                if r and r[0]:
                    _ME.add(r[0].split("@")[0])
        except Exception:
            pass
    return _ME


# ------------------------------------------------------------------ protobuf blobs (reactions, replies, link previews)
def _varint(b, i):
    r = sh = 0
    while True:
        x = b[i]; i += 1; r |= (x & 0x7F) << sh; sh += 7
        if x < 0x80:
            return r, i


def _pb(b):
    out, i = [], 0
    try:
        while i < len(b):
            k, i = _varint(b, i)
            f, w = k >> 3, k & 7
            if w == 0:
                v, i = _varint(b, i)
            elif w == 2:
                ln, i = _varint(b, i); v = b[i:i + ln]; i += ln
            elif w == 1:
                v = b[i:i + 8]; i += 8
            elif w == 5:
                v = b[i:i + 4]; i += 4
            else:
                break
            out.append((f, v))
    except Exception:
        pass
    return out


def _s(v):
    try:
        return v.decode() if isinstance(v, bytes) else None
    except Exception:
        return None


def reactions(blob):
    """ZWAMESSAGEINFO.ZRECEIPTINFO: field 7 -> repeated 1 {1 id, 2 sender, 3 emoji, 4 ms}. Returns emoji list."""
    out = []
    for f, v in _pb(blob or b""):
        if f == 7 and isinstance(v, bytes):
            for f2, v2 in _pb(v):
                if f2 == 1 and isinstance(v2, bytes):
                    e = next((_s(x) for f3, x in _pb(v2) if f3 == 3), None)
                    if e:
                        out.append(e)
    return out


def meta(blob):
    """ZWAMEDIAITEM.ZMETADATA: 5 quoted stanza id, 6 quoted sender, 19.6 {1 url, 6 title} link preview."""
    d = {}
    for f, v in _pb(blob or b""):
        if f == 5:
            d["q_sid"] = _s(v)
        elif f == 6:
            d["q_from"] = _s(v)
        elif f == 19 and isinstance(v, bytes):
            for f2, v2 in _pb(v):
                if f2 == 6 and isinstance(v2, bytes):
                    for f3, v3 in _pb(v2):
                        if f3 == 1:
                            d["lurl"] = _s(v3)
                        elif f3 == 6:
                            d["ltitle"] = clean(_s(v3) or "")
    return d


NOQUERY_RX = re.compile(r"instagram\.com|linkedin\.com|lnkd\.in|x\.com|twitter\.com|facebook\.com|threads\.net|naukri\.com|youtu\.be|"
                        r"youtube\.com/shorts|share\.google|reddit\.com|medium\.com|substack\.com", re.I)


def clean_url(u):
    """Strip tracking junk so links are short but still open the same page."""
    u = u.rstrip(".,;:!?*_")
    try:
        sp = urlsplit(u)
        if NOQUERY_RX.search(sp.netloc + sp.path):
            q = []  # these sites only use the query for tracking
        else:
            q = [(k, v) for k, v in parse_qsl(sp.query, keep_blank_values=True)
                 if not TRACKING.match(k) and not k.lower().startswith("utm")]
        return urlunsplit((sp.scheme, sp.netloc.replace("www.", "", 1), sp.path, urlencode(q), ""))
    except Exception:
        return u


def link_kind(u):
    return "meeting" if MEETING_RX.search(u) else "social" if SOCIAL_RX.search(u) else "read"


# ------------------------------------------------------------------ chats
def chats(unread_only=True, all_types=False):
    types = "(0,1,4)" if not all_types else "(0,1,2,3,4)"
    q = f"""select c.Z_PK pk, c.ZPARTNERNAME name, c.ZCONTACTJID jid, c.ZSESSIONTYPE type, c.ZUNREADCOUNT unread,
                   c.ZARCHIVED archived, c.ZLASTMESSAGEDATE last, c.ZFLAGS flags, p.ZMUTEDUNTIL muted
            from ZWACHATSESSION c left join ZWACHATPUSHCONFIG p on p.ZJID=c.ZCONTACTJID
            where c.ZSESSIONTYPE in {types} and coalesce(c.ZREMOVED,0)=0 and coalesce(c.ZHIDDEN,0)=0
            {"and c.ZUNREADCOUNT<>0" if unread_only else ""} order by c.ZLASTMESSAGEDATE desc"""
    con = db()
    out = []
    now = time.time() - EPOCH
    for r in con.execute(q):
        d = dict(r)
        d["name"] = clean(d["name"] or who(d["jid"]))
        d["muted"] = bool(d["muted"] and d["muted"] > now)
        out.append(d)
    return out


UNSAVED = 0x4000000  # ZWACHATSESSION.ZFLAGS bit: number not in the address book (verified via saved vs unsaved chats)


def spam_score(con, chat):
    """0-1 normal, >=3 likely business/promo (digest skips it). Only 1:1 chats are scored; groups are never skipped.
    +2 verified business (unsaved but has a real name, e.g. "Domino's Pizza India")  +1 unsaved phone number
    +2 sent business template messages  +1 promo wording  +1 I never wrote in this chat."""
    if chat["type"] != 0:
        return 0
    s = 0
    if (chat.get("flags") or 0) & UNSAVED:
        s += 1 if re.match(r"^[+\d\s()\-‑]+$", chat["name"]) else 2
    rows = con.execute("""select ZMESSAGETYPE t, coalesce(ZTEXT,'') x from ZWAMESSAGE where ZCHATSESSION=? and ZISFROMME=0
                          order by ZMESSAGEDATE desc limit 8""", (chat["pk"],)).fetchall()
    if any(r["t"] in TEMPLATE for r in rows):
        s += 2
    if any(SPAM_RX.search(r["x"]) for r in rows):
        s += 1
    mine = con.execute("select count(*) from ZWAMESSAGE where ZCHATSESSION=? and ZISFROMME=1", (chat["pk"],)).fetchone()[0]
    if mine == 0:
        s += 1
    return s


def find_chat(key):
    con = db()
    if str(key).isdigit():
        r = [c for c in chats(False, True) if c["pk"] == int(key)]
    else:
        allc = chats(False)
        k = key.lower()
        r = [c for c in allc if c["name"].lower() == k] or [c for c in allc if k in c["name"].lower()]
    if len(r) != 1:
        sys.exit(f"{'no' if not r else len(r)} chats match {key!r}: " + "; ".join(f"{c['pk']}={c['name']}" for c in r[:15]))
    return r[0]


# ------------------------------------------------------------------ messages
def fetch(con, pk, since=None):
    q = """select m.Z_PK id, m.ZMESSAGETYPE t, m.ZISFROMME me, m.ZMESSAGEDATE d, m.ZTEXT x, m.ZFROMJID fj, m.ZSTANZAID sid,
                  gm.ZMEMBERJID mj, mi.ZTITLE cap, mi.ZVCARDNAME vc, mi.ZMOVIEDURATION dur, mi.ZMETADATA md,
                  mi.ZMEDIALOCALPATH path, i.ZRECEIPTINFO ri
           from ZWAMESSAGE m left join ZWAGROUPMEMBER gm on gm.Z_PK=m.ZGROUPMEMBER
           left join ZWAMEDIAITEM mi on mi.Z_PK=m.ZMEDIAITEM left join ZWAMESSAGEINFO i on i.Z_PK=m.ZMESSAGEINFO
           where m.ZCHATSESSION=? {} order by m.ZMESSAGEDATE"""
    if since:
        rows = [dict(r) for r in con.execute(q.format("and m.ZMESSAGEDATE>=?"), (pk, since - EPOCH))]
    else:
        rows = [dict(r) for r in con.execute(q.format(""), (pk,))]
    return enrich(con, pk, rows)


def enrich(con, pk, msgs):
    """Adds react (emoji list), replies (# later msgs quoting it), q (quoted sender+snippet), ltitle, me_quoted, mentions_me."""
    if not msgs:
        return msgs
    lo = msgs[0]["d"]
    quoted = {}
    for (md,) in con.execute("""select mi.ZMETADATA from ZWAMESSAGE m join ZWAMEDIAITEM mi on mi.Z_PK=m.ZMEDIAITEM
                                where m.ZCHATSESSION=? and m.ZMESSAGEDATE>=? and mi.ZMETADATA is not null""", (pk, lo)):
        q = meta(md).get("q_sid")
        if q:
            quoted[q] = quoted.get(q, 0) + 1
    mine = me_ids()
    for m in msgs:
        md = meta(m.pop("md", None))
        m["react"] = reactions(m.pop("ri", None))
        m["replies"] = quoted.get(m["sid"], 0)
        m["ltitle"] = md.get("ltitle")
        m["q"] = None
        m["me_quoted"] = False
        if md.get("q_sid"):
            r = con.execute("select ZISFROMME, ZTEXT, ZMESSAGETYPE from ZWAMESSAGE where ZSTANZAID=? and ZCHATSESSION=?",
                            (md["q_sid"], pk)).fetchone()
            if r:
                m["me_quoted"] = bool(r[0])
                snip = mention_names(URL_RX.sub("[link]", re.sub(r"\s+", " ", r[1] or f"[{MEDIA.get(r[2], 'msg')}]")))[:50]
                m["q"] = ("Me" if r[0] else who(md.get("q_from"))) + ": " + snip
        m["mentions_me"] = any(f"@{d}" in (m["x"] or "") for d in mine)
    return msgs


def unread_slice(con, chat, ctx=2):
    """(messages, index_of_first_unread). Takes the tail of the chat back to the N-th newest countable incoming msg."""
    n = chat["unread"]
    rows = con.execute("""select ZMESSAGEDATE from ZWAMESSAGE where ZCHATSESSION=? and ZISFROMME=0
                          and ZMESSAGETYPE not in (6,10,59) order by ZMESSAGEDATE desc limit 1 offset ?""",
                       (chat["pk"], max(n, 1) - 1)).fetchone()
    last_any = con.execute("""select ZMESSAGEDATE, ZMESSAGETYPE from ZWAMESSAGE where ZCHATSESSION=? and ZISFROMME=0
                              order by ZMESSAGEDATE desc limit 1""", (chat["pk"],)).fetchone()
    if not rows:
        if last_any and last_any[1] in SYSTEM:
            chat["system_only"] = True
        return [], 0
    start = rows[0]
    # Guard 1: unread can't precede my own last message (I was in the chat then).
    mine = con.execute("select max(ZMESSAGEDATE) from ZWAMESSAGE where ZCHATSESSION=? and ZISFROMME=1", (chat["pk"],)).fetchone()[0]
    if mine and mine > start:
        start = mine + 0.001
        if not con.execute("select 1 from ZWAMESSAGE where ZCHATSESSION=? and ZMESSAGEDATE>=? and ZISFROMME=0 and ZMESSAGETYPE not in (6,10,59)",
                           (chat["pk"], start)).fetchone():
            chat["after_me"] = True  # I replied after the last incoming msg: count is stale (read on phone?)
            return [], 0
    # Guard 2: the count came from system events only (e.g. community "added you") -> nothing real to read.
    if last_any and last_any[1] in SYSTEM and last_any[0] - start > 7 * 86400:
        chat["system_only"] = True
        return [], 0
    before = con.execute("""select ZMESSAGEDATE from ZWAMESSAGE where ZCHATSESSION=? and ZMESSAGEDATE<? and ZMESSAGETYPE not in (6,10,59)
                            order by ZMESSAGEDATE desc limit 1 offset ?""", (chat["pk"], start, max(ctx, 1) - 1)).fetchone()
    lo = before[0] if (before and ctx) else start
    msgs = fetch(con, chat["pk"], lo + EPOCH)
    first = next((i for i, m in enumerate(msgs) if m["d"] >= start), 0)
    return msgs, first


def eng(m):
    """Engagement tag: {❤️3 😂2 ↩4}"""
    if not m["react"] and not m["replies"]:
        return ""
    c = {}
    for e in m["react"]:
        c[e] = c.get(e, 0) + 1
    parts = [f"{e}{n}" for e, n in sorted(c.items(), key=lambda kv: -kv[1])[:3]]
    if m["replies"]:
        parts.append(f"↩{m['replies']}")
    return " {" + " ".join(parts) + "}"


def score(m):
    return len(m["react"]) + 2 * m["replies"]


def mention_names(t):
    mine = me_ids()
    return re.sub(r"@(\d{8,})", lambda g: "@YOU" if g.group(1) in mine else "@" + who(g.group(1) + "@lid").lstrip("~"), t)


def fmt(m, group, clip):
    if m["t"] in SYSTEM:
        return None  # joins/leaves/settings/encryption notices: noise
    t = (m["x"] or "").strip()
    if m["t"] == 14:
        t = "[deleted message]"
    elif m["t"] in MEDIA or (m["cap"] and not t):
        kind = MEDIA.get(m["t"], f"type{m['t']}")
        extra = m["cap"] or (m["x"] if m["t"] == 8 else "") or (m["vc"] if m["t"] == 4 else "")
        if m["t"] == 3 and m["dur"]:
            extra = f"{m['dur']}s voice note"
        t = f"[{kind}{': ' + extra.strip() if extra else ''}]" + ("" if m["t"] == 8 or not m["x"] or m["x"] == extra else " " + t)
    elif m["t"] in TEMPLATE:
        t = "[biz-template] " + t
    elif not t:
        t = f"[type{m['t']}]"
    t = mention_names(re.sub(r"\s+", " ", t))
    urls = [clean_url(u) for u in URL_RX.findall(t)]
    t = URL_RX.sub(lambda g: clean_url(g.group(0)), t)
    if len(t) > clip:  # clip prose, NEVER drop links
        cut = t[:clip]
        lost = [u for u in urls if u not in cut]
        t = cut + f"…(+{len(t) - clip})" + ("" if not lost else " links: " + " ".join(lost))
    if m.get("ltitle") and urls:
        t += f" «{m['ltitle'][:90]}»"
    if m.get("q"):
        t = f"↪{m['q']} | " + t
    sender = "Me" if m["me"] else (who(m["mj"]) if group else "")
    return f"{ts(m['d']):%H:%M} {sender + ': ' if sender else ''}{t}{eng(m)}"


def render(chat, msgs, first, clip=400, mx=250, total_hint=None):
    group = chat["type"] in (1, 4)
    head = msgs[:first]
    body = msgs[first:]
    dropped = max(0, len(body) - mx) if mx else 0
    body = body[-mx:] if mx else body
    flags = "".join(f for f, on in (("G", chat["type"] == 1), ("C", chat["type"] == 4), ("M", chat["muted"]),
                                     ("A", chat["archived"])) if on)
    out = [f"## {chat['name']} [pk {chat['pk']}{' ' + flags if flags else ''}] unread={chat['unread']}"]
    if chat.get("after_me"):
        return out[0] + " (you already replied after the last incoming message; nothing new)"
    if chat.get("system_only"):
        return out[0] + " (only system events: joins/settings; nothing to read)"
    n_body = sum(1 for m in body if not m["me"] and m["t"] not in SYSTEM)
    if chat["unread"] > 0 and not msgs:
        out.append("(no messages found locally: history not synced to this computer)")
    elif chat["unread"] > 0 and n_body < chat["unread"] and first == 0 and not head:
        out.append(f"(only {n_body}/{chat['unread']} unread messages stored locally)")
    if dropped:
        out.append(f"(oldest {dropped} messages omitted; rerun: read {chat['pk']} --max 0)")
    day = None
    prev = None
    rep = 0
    lines = []
    for i, m in enumerate(head + body):
        if i == len(head) and head:
            lines.append("--- unread ---")
        line = fmt(m, group, clip)
        if line is None:
            continue
        core = line[6:]
        if core == prev and not eng(m):  # collapse forwarded / repeated duplicates
            rep += 1
            continue
        if rep:
            lines.append(f"  (×{rep + 1})")
            rep = 0
        prev = core
        d = ts(m["d"]).date()
        if d != day:
            lines.append(f"[{d:%a %d %b}]")
            day = d
        lines.append(line)
    if rep:
        lines.append(f"  (×{rep + 1})")
    return "\n".join(out + lines)


def gallery(items, outd):
    """items: [(thumb, full, label)] -> small self-contained HTML strip. Thumbs only (~10 KB each): the chat widget
    truncates large files, which broke an earlier version that embedded full-size images. In chat UIs that support it
    (e.g. Hermes `data-hermes-send`), a click asks the agent to show the full image; elsewhere the attribute is ignored."""
    import base64, html
    def uri(f, maxpx):
        tmp = f + f".{maxpx}.jpg"
        shrink(f, tmp, maxpx, 55)
        return "data:image/jpeg;base64," + base64.b64encode(open(tmp if os.path.exists(tmp) else f, "rb").read()).decode()
    cards = "".join(
        f'<figure data-hermes-send="Show this WhatsApp image: {html.escape(full)}" title="Show full size in chat">'
        f'<img src="{uri(full, 220)}"><figcaption>{html.escape(label)}</figcaption></figure>' for thumb, full, label in items)
    page = ("<style>.g{display:flex;gap:10px;flex-wrap:wrap;align-items:flex-start}"
            "figure{margin:0;width:120px;cursor:pointer}"
            "figure img{width:120px;height:120px;object-fit:cover;border-radius:8px;border:1px solid var(--border);display:block}"
            "figure:hover img{outline:2px solid var(--accent)}"
            "figcaption{font-size:11px;color:var(--muted-foreground);margin-top:4px;line-height:1.3}</style>"
            f'<div class="g">{cards}</div>')
    out = os.path.join(outd, "memes.html")
    open(out, "w").write(page)
    return out


# ------------------------------------------------------------------ commands
def opt(name, default, cast=int):
    if name in sys.argv:
        i = sys.argv.index(name)
        v = sys.argv[i + 1]
        del sys.argv[i:i + 2]
        return cast(v)
    return default


def flag(name):
    if name in sys.argv:
        sys.argv.remove(name)
        return True
    return False


def parse_window(s):
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([hdm])", s)
    if not m:
        sys.exit("window like 6h / 2d / 30m")
    return time.time() - float(m.group(1)) * {"h": 3600, "d": 86400, "m": 60}[m.group(2)]


def health():
    running = LINUX or subprocess.run(["pgrep", "-x", "WhatsApp"], capture_output=True).returncode == 0  # Linux: sync just succeeded
    con = db()
    newest = con.execute("select max(ZMESSAGEDATE) from ZWAMESSAGE").fetchone()[0]
    age = (time.time() - EPOCH - (newest or 0)) / 3600
    print(f"app_running={running} newest_msg={ts(newest):%Y-%m-%d %H:%M} ({age:.1f}h ago)")
    if not running:
        print("WARN: WhatsApp not running -> DB is not receiving new messages. `open -a WhatsApp`, wait ~20s, rerun.")
    elif age > 12:
        print("WARN: newest message is old; phone may not be syncing (open WhatsApp on the phone).")


STATE = os.path.join(os.environ.get("TMPDIR", "/tmp"), "wa_brief_state.json")


def _incoming(msgs):
    return [m["id"] for m in msgs if not m["me"] and m["t"] not in SYSTEM and m["t"] != 71]


def save_brief_state(scope, mx):
    """Remember exactly which incoming messages the brief showed, so `readable` can tell what is safe to mark read."""
    st = {"at": time.time(), "chats": {}}
    for c, msgs, first in scope:
        body = msgs[first:]
        st["chats"][str(c["pk"])] = {"name": c["name"], "ids": _incoming(body[-mx:] if mx else body),
                                     "partial": bool(mx and len(body) > mx)}
    json.dump(st, open(STATE, "w"), ensure_ascii=False)


def readable(con, max_age=6 * 3600):
    """Unread chats whose WHOLE unread span was shown in the last brief -> safe to mark read.
    Skips: chats not in the brief, chats with messages that arrived after it, truncated chats, chats the user
    marked unread by hand (ZUNREADCOUNT=-1, a reminder), and ghost counts (nothing real to read)."""
    try:
        st = json.load(open(STATE))
    except Exception:
        return {"ok": [], "skip": [], "error": "no brief state; run brief first"}
    if time.time() - st["at"] > max_age:
        return {"ok": [], "skip": [], "error": "brief is older than 6 h; run brief again"}
    ok, skip = [], []
    for c in chats(True):
        if c["unread"] < 0:
            skip.append({"name": c["name"], "why": "marked unread by hand"}); continue
        msgs, first = unread_slice(con, c, 0)
        if c.get("system_only") or c.get("after_me"):
            continue
        b = st["chats"].get(str(c["pk"]))
        if not b:
            skip.append({"name": c["name"], "why": "not in the brief"}); continue
        if b["partial"]:
            skip.append({"name": c["name"], "why": "brief was truncated"}); continue
        new = set(_incoming(msgs[first:])) - set(b["ids"])
        if new:
            skip.append({"name": c["name"], "why": f"{len(new)} new since brief"}); continue
        ok.append({"pk": c["pk"], "name": c["name"], "unread": c["unread"]})
    return {"ok": ok, "skip": skip}


def main():
    a = sys.argv
    ctx, clip, mx = opt("--ctx", 2), opt("--clip", 400), opt("--max", 250)
    last, since = opt("--last", 0), opt("--since", None, str)
    day = opt("--day", None, str)  # today | yesterday | YYYY-MM-DD  (calendar day, local time)
    out_file = opt("--out", None, str)
    grep = (opt("--grep", "", str) or "").lower()
    inc_spam, all_types, no_tx = flag("--include-spam"), flag("--all-types"), flag("--no-transcript")
    cmd = a[1] if len(a) > 1 else "list"
    if LINUX and cmd in ("health", "list", "digest", "read", "brief", "since", "readable"):
        t = (day_start(day).timestamp() if day and cmd == "brief" else parse_window(since) if since else
             parse_window(a[2]) if cmd == "since" and len(a) > 2 else None)
        sync(t, a[2] if cmd == "read" and len(a) > 2 else None, last)
    con = db()
    buf = []
    p = buf.append

    if cmd == "health":
        return health()
    if cmd == "list":
        cs = chats(True, all_types)
        rows, ghost = [], []
        for c in cs:
            if c["type"] in (0, 1, 4):
                unread_slice(con, c, 0)
                if c.get("system_only") or c.get("after_me"):
                    ghost.append(c)
                    continue
            rows.append(c)
        p(f"unread_chats={len(rows)} unread_msgs={sum(max(c['unread'], 0) for c in rows)} (should match the app's Unread chip)"
          f"  flags: G group C community M muted A archived $ likely-business")
        for c in rows:
            sp = spam_score(con, c)
            fl = "".join(f for f, on in (("G", c["type"] == 1), ("C", c["type"] == 4), ("M", c["muted"]),
                                         ("A", c["archived"]), ("$", sp >= 3)) if on)
            lm = con.execute("""select ZTEXT, ZMESSAGETYPE from ZWAMESSAGE where ZCHATSESSION=? order by ZMESSAGEDATE desc limit 1""",
                             (c["pk"],)).fetchone()
            prev = re.sub(r"\s+", " ", (lm[0] or ("[system]" if lm[1] in SYSTEM else f"[{MEDIA.get(lm[1], 'type' + str(lm[1]))}]")) if lm else "")[:70]
            p(f"{c['pk']:>5} {c['unread']:>4} {fl:5} {c['name'][:40]:40} {ts(c['last']):%d%b %H:%M} | {prev}")
        if ghost:
            p("ignored (count with nothing real to read): " + ", ".join(f"{c['name']} [pk {c['pk']}]" for c in ghost))
    elif cmd == "digest":
        cs = chats(True)
        skipped, ghosts = [], []
        for c in cs:
            if grep and grep not in c["name"].lower():
                continue
            sp = spam_score(con, c)
            if sp >= 3 and not inc_spam:
                skipped.append(c)
                continue
            msgs, first = unread_slice(con, c, ctx)
            if c.get("system_only") or c.get("after_me"):
                ghosts.append(c["name"])
                continue
            p(render(c, msgs, first, clip, mx))
            p("")
        if ghosts:
            p("(ignored, nothing real unread: " + ", ".join(ghosts) + ")")
        if skipped:
            p("## SKIPPED as likely business/promo (verify names; rerun with --include-spam or `read <pk>`):")
            p("; ".join(f"{c['name']} [pk {c['pk']}] ({c['unread']})" for c in skipped))
        if not cs:
            p("No unread chats.")
    elif cmd == "read":
        c = find_chat(a[2])
        if since:
            msgs, first = fetch(con, c["pk"], parse_window(since)), 0
        elif last:
            msgs = fetch(con, c["pk"])[-last:]
            first = 0
        else:
            if c["unread"] == 0:
                p(f"(chat has 0 unread; use --last N or --since 6h)")
            msgs, first = unread_slice(con, c, ctx)
        p(render(c, msgs, first, clip, mx))
    elif cmd == "brief":
        scope = []  # (chat, msgs, first_unread_idx)
        t1 = None
        if day:
            d0 = day_start(day)
            t0, t1 = d0.timestamp(), (d0 + timedelta(days=1)).timestamp()
            since = f"{d0:%a %d %b}"
        if since:
            t0 = t0 if day else parse_window(since)
            for c in chats(False):
                if (grep and grep not in c["name"].lower()) or ts(c["last"]).timestamp() < t0:
                    continue
                if not inc_spam and spam_score(con, c) >= 3:
                    continue
                msgs = fetch(con, c["pk"], t0)
                if t1:
                    msgs = [m for m in msgs if m["d"] + EPOCH < t1]
                if any(m["t"] not in SYSTEM for m in msgs):
                    scope.append((c, msgs, 0))
        else:
            for c in chats(True):
                if (grep and grep not in c["name"].lower()) or (not inc_spam and spam_score(con, c) >= 3):
                    continue
                msgs, first = unread_slice(con, c, ctx)
                if msgs and not (c.get("system_only") or c.get("after_me")):
                    scope.append((c, msgs, first))
        save_brief_state(scope, mx)
        if not scope:
            p("Nothing in scope (no unread chats). Try: brief --since 24h")
        new = [(c, m) for c, ms, f in scope for m in ms[f:] if not m["me"] and m["t"] not in SYSTEM and m["t"] != 71]  # 71 = Meta AI
        p(f"# BRIEF scope={(since if day else 'last ' + since) if since else 'unread'} chats={len(scope)} msgs={len(new)} "
          f"(you={sorted(me_ids())})")
        # 1. for you
        fy = [(c, m) for c, m in new if m["t"] not in (58, 71) and (m["mentions_me"] or m["me_quoted"] or c["type"] == 0)]
        p("\n## FOR YOU (mentions of you, replies to your messages, direct messages)")
        for c, m in fy:
            why = "@you" if m["mentions_me"] else "reply-to-you" if m["me_quoted"] else "DM"
            p(f"- [{why}] {c['name']}: {fmt(m, c['type'] != 0, 300)}")
        if not fy:
            p("- none")
        # 2. links
        seen, links, meets = set(), [], []
        for c, m in new:
            for u in URL_RX.findall((m["x"] or "") + " " + (m["cap"] or "")):
                u = clean_url(u)
                if u in seen:
                    continue
                seen.add(u)
                ctxt = mention_names(re.sub(r"\s+", " ", URL_RX.sub("", (m["x"] or "") + " " + (m["cap"] or "")))).strip()[:110]
                row = (score(m), c["name"], who(m["mj"]) if c["type"] != 0 else c["name"], u, m.get("ltitle") or "", ctxt, eng(m), ts(m["d"]))
                (meets if link_kind(u) == "meeting" else links).append(row)
        p(f"\n## LINKS ({len(links)} unique; kind: read = article/doc/repo/post, social = reel/short/tweet). Pick what's worth opening.")
        for sc, chat, snd, u, title, ctxt, e, d in sorted(links, key=lambda r: (link_kind(r[3]) != "read", -r[0], r[7])):
            p(f"- [{link_kind(u)}] {u}" + (f" «{title[:90]}»" if title else "") + f" | {chat} / {snd} {d:%H:%M}{e}"
              + (f" | {ctxt}" if ctxt else ""))
        if meets:
            p("meeting links (don't open; mention only if the meeting is still upcoming): " +
              "; ".join(f"{r[1]} {r[7]:%d%b %H:%M} {r[3]}" for r in meets))
        # 3. top media
        media = sorted([(score(m), c, m) for c, m in new if m["t"] in (1, 2, 11, 13, 20) and score(m) >= 2],
                       key=lambda r: -r[0])[:6]
        p("\n## TOP MEDIA by reactions/replies (gallery= is an HTML thumbnail strip; see SKILL.md for how to show it)")
        gal = []
        for sc, c, m in media:
            path = os.path.join(BASE, "Message", m["path"]) if m["path"] else None
            ok = path and os.path.exists(path)
            if ok:  # copy to a space-free path (the container path has spaces) so chat UIs and `open` handle it
                import shutil
                outd = os.path.join(os.environ.get("TMPDIR", "/tmp"), "wa_media")
                os.makedirs(outd, exist_ok=True)
                dst = os.path.join(outd, f"{ts(m['d']):%m%d_%H%M}_{m['id']}{os.path.splitext(path)[1]}")
                shutil.copy2(path, dst)
                thumb = os.path.join(outd, f"thumb_{ts(m['d']):%m%d_%H%M}_{m['id']}.jpg")
                if m["t"] in (1, 20):  # small preview for the chat; full-size copy stays next to it
                    shrink(dst, thumb, 240, 60)
                if m["t"] in (1, 20):
                    gal.append((thumb, dst, f"{c['name'][:22]} · {eng(m).strip(' {}')}"))
                path = dst
            p(f"- {c['name']} / {who(m['mj']) if c['type'] != 0 else c['name']} {ts(m['d']):%H:%M} {MEDIA.get(m['t'])}"
              f"{': ' + m['cap'] if m['cap'] else ''}{eng(m)} -> {path if ok else '(file not downloaded)'}")
        if not media:
            p("- none with 2+ reactions/replies")
        elif gal:
            p(f"gallery={gallery(gal[:4], os.path.dirname(gal[0][1]))}")
        # 4. transcripts
        if not no_tx:
            p("\n## TRANSCRIPTS")
            for c, msgs, first in scope:
                p(render(c, msgs, first, clip, mx))
                p("")
    elif cmd == "readable":
        print(json.dumps(readable(con), ensure_ascii=False))
        return
    elif cmd == "since":
        t0 = parse_window(a[2])
        for c in chats(False):
            if grep and grep not in c["name"].lower():
                continue
            if ts(c["last"]).timestamp() < t0:
                continue
            msgs = fetch(con, c["pk"], t0)
            if not any(m["t"] not in (6, 59) for m in msgs):
                continue
            if not inc_spam and spam_score(con, c) >= 3:
                continue
            p(render(c, msgs, 0, clip, mx))
            p("")
    else:
        sys.exit(__doc__)

    text = "\n".join(buf)
    if out_file:
        open(out_file, "w").write(text)
        print(f"wrote {out_file}: {len(text)} chars, ~{len(text) // 4} tokens")
    else:
        print(text)


if __name__ == "__main__":
    main()
