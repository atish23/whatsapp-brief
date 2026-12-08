#!/usr/bin/env node
// Linux data source: copy what WhatsApp Web has into a database shaped like the macOS ChatStorage.sqlite,
// so wa_db.py works unchanged. Never opens a chat, never sends anything. Needs Node >= 22.13 and Chrome/Chromium.
//
//   wa_sync.mjs <outdir> [--since <unix>] [--chat <pk|name> --last N]
//
// WhatsApp Web runs in its own browser profile with a DevTools port on 127.0.0.1 (link it once with the QR code).
import { DatabaseSync } from "node:sqlite";
import { mkdirSync, readFileSync, writeFileSync, renameSync, rmSync, existsSync } from "node:fs";
import { connect, die } from "./wa_cdp.mjs";

const EPOCH = 978307200; // Core Data epoch (2001-01-01)

const args = process.argv.slice(2);
const opt = (name) => { const i = args.indexOf(name); return i < 0 ? null : args.splice(i, 2)[1]; };
const since = Number(opt("--since") || 0), wantChat = opt("--chat"), wantLast = Number(opt("--last") || 0);
const OUT = args[0] || die("usage: wa_sync.mjs <outdir> [--since <unix>] [--chat <pk|name> --last N]");

// ---------------------------------------------------------------- code that runs inside the page
async function collect({ since, wantJid, wantLast }) {
  const R = window.require, C = R("WAWebCollections"), Me = R("WAWebUserPrefsMeUser"), Api = R("WAWebApiContact");
  const Loader = R("WAWebChatLoadMessages");
  const wid = (w) => (w ? w._serialized || String(w) : null);
  const SYSTEM = new Set(["gp2", "e2e_notification", "notification_template", "message_history_notice", "protocol", "call_log", "notification", "broadcast_notification", "group_notification"]);
  const list = (c) => c.msgs.getModelsArray();
  const countable = (c) => list(c).filter((m) => !m.id.fromMe && !SYSTEM.has(m.type)).length;
  const phone = (w) => {
    if (!w) return null;
    if (w.server === "c.us") return w.user;
    try { return Api.getPhoneNumber(w)?.user || null; } catch { return null; }
  };

  const chats = C.Chat.getModelsArray().filter((c) => ["c.us", "lid", "g.us"].includes(c.id.server) && !c.isLocked);

  // 1. load older history where the brief needs it
  const loadWhile = async (c, need) => {
    for (let i = 0; i < 60 && need(); i++) {
      const n = list(c).length;
      try { await Loader.loadEarlierMsgs({ chat: c }); } catch { return; }
      if (list(c).length === n) return;
    }
  };
  const oldest = (c) => Math.min(...list(c).map((m) => m.t), Infinity);
  for (const c of chats) {
    if (c.unreadCount > 0) await loadWhile(c, () => countable(c) < c.unreadCount + 3 || (c.id.server !== "g.us" && list(c).length < 20));
    if (since && c.t >= since) await loadWhile(c, () => oldest(c) >= since);
    if (wantJid === wid(c.id)) await loadWhile(c, () => list(c).length < (wantLast || 30));
  }

  // 2. serialize
  const looksBinary = (s) => s.length > 200 && !/\s/.test(s);
  const str = (s) => (typeof s === "string" && !looksBinary(s) ? s : "");
  const out = { chats: [], people: {}, me: { pn: Me.getMaybeMePnUser()?.user, lid: Me.getMaybeMeLidUser()?.user } };
  const person = (w, notify) => {
    const key = wid(w);
    if (!key) return;
    if (!out.people[key]) {
      const k = C.Contact.get(w) || {};
      out.people[key] = { name: k.name || null, biz: k.verifiedName || null, push: k.pushname || null, phone: phone(w), user: w.user };
    }
    out.people[key].push ||= notify || null;
  };
  const wantMedia = [];
  for (const c of chats) {
    const group = c.id.server === "g.us";
    if (!group) person(c.id);
    const msgs = list(c);
    const replies = {};
    for (const m of msgs) if (m.quotedStanzaID) replies[m.quotedStanzaID] = (replies[m.quotedStanzaID] || 0) + 1;
    const rows = [];
    for (const m of msgs) {
      const author = group && !m.id.fromMe ? m.author || m.id.participant : null;
      if (author) person(author, m.notifyName);
      const reactions = [];
      if (m.hasReaction) {
        try {
          const r = await C.Reactions.find(m.id);
          for (const a of r.reactions.getModelsArray()) for (let i = 0; i < a.senders.length; i++) reactions.push(a.aggregateEmoji);
        } catch {}
      }
      let quoted = null;
      if (m.quotedStanzaID) {
        const q = m.quotedMsg || {}, from = m.quotedParticipant;
        quoted = {
          sid: m.quotedStanzaID, from: wid(from),
          me: !!from && [out.me.pn, out.me.lid].includes(from.user),
          text: q.type === "chat" ? str(q.body) : str(q.caption),
        };
        if (from) person(from);
      }
      const plain = m.type === "chat";
      rows.push({
        key: wid(m.id), sid: m.id.id, t: m.t, me: !!m.id.fromMe, author: wid(author), type: m.type, subtype: m.subtype || "",
        text: plain ? m.body || "" : m.type === "document" ? m.filename || "" : ["image", "video", "audio", "ptt", "sticker", "album", "vcard", "multi_vcard", "location", "revoked"].includes(m.type) ? "" : str(m.body) || str(m.caption),
        caption: plain ? "" : str(m.caption) || str(m.pollName),
        vcard: m.vcardFormattedName || null, duration: Number(m.duration) || 0, gif: !!m.isGif, viewOnce: !!m.isViewOnce,
        template: !!m.isFromTemplate, link: m.subtype === "url" ? m.matchedText || null : null,
        linkTitle: m.subtype === "url" ? str(m.title) : "", reactions, quoted,
      });
      const score = reactions.length + 2 * (replies[m.id.id] || 0);
      if (m.type === "image" && !m.isViewOnce && !m.id.fromMe && score >= 2 && m.t >= (since || Date.now() / 1000 - 7 * 86400)) wantMedia.push({ m, score });
    }
    const contact = group ? null : C.Contact.get(c.id);
    const unsaved = !group && !contact?.name;
    const pn = group ? null : phone(c.id);
    out.chats.push({
      jid: wid(c.id), group, community: group && !!c.groupMetadata?.defaultSubgroup,
      name: unsaved ? contact?.verifiedName || (pn ? "+" + pn : c.formattedTitle) : c.formattedTitle,
      unread: c.unreadCount || 0, archived: !!c.archive, muted: c.muteExpiration || 0, t: c.t || 0, unsaved, rows,
    });
  }

  // 3. fetch only the images the brief may show (most reacted)
  const noop = { addAnnotations() { return this; }, addPoint() { return this; } };
  out.media = {};
  for (const { m } of wantMedia.sort((a, b) => b.score - a.score).slice(0, 8)) {
    try {
      const buf = await R("WAWebDownloadManager").downloadManager.downloadAndMaybeDecrypt({
        directPath: m.directPath, encFilehash: m.encFilehash, filehash: m.filehash, mediaKey: m.mediaKey,
        mediaKeyTimestamp: m.mediaKeyTimestamp, type: m.type, mimetype: m.mimetype, signal: AbortSignal.timeout(15000), downloadQpl: noop,
      });
      const url = await new Promise((ok) => { const f = new FileReader(); f.onload = () => ok(f.result); f.readAsDataURL(new Blob([buf])); });
      out.media[wid(m.id)] = url.slice(url.indexOf(",") + 1);
    } catch {}
  }
  return JSON.stringify(out);
}

// ---------------------------------------------------------------- protobuf encoding (mirrors wa_db.py's decoders)
const varint = (n) => { const b = []; do { b.push(n % 128 | (n >= 128 ? 128 : 0)); n = Math.floor(n / 128); } while (n); return Buffer.from(b); };
const field = (f, v) => { const b = Buffer.from(v); return Buffer.concat([varint(f * 8 + 2), varint(b.length), b]); };

function typeCode(m) {
  if (m.viewOnce) return 20;
  if (SYSTEM_TYPES.has(m.type)) return m.type === "call_log" ? 59 : 6;
  if (m.type === "chat") return m.subtype === "url" ? 7 : 0;
  if (m.type === "video") return m.gif ? 11 : 2;
  if (["interactive", "template", "list", "hsm", "product", "order"].includes(m.type) || (m.template && !m.me)) return 32;
  if (["template_button_reply", "buttons_response", "list_response"].includes(m.type)) return 0;
  return { image: 1, audio: 3, ptt: 3, vcard: 4, multi_vcard: 4, location: 5, document: 8, revoked: 14, sticker: 15, poll_creation: 46, album: 66, rich_response: 71 }[m.type] ?? 19;
}
const SYSTEM_TYPES = new Set(["gp2", "e2e_notification", "notification_template", "message_history_notice", "protocol", "call_log", "notification", "broadcast_notification", "group_notification"]);

// ---------------------------------------------------------------- database
function write(data) {
  mkdirSync(`${OUT}/Message`, { recursive: true, mode: 0o700 });
  mkdirSync(`${OUT}/Library/Preferences`, { recursive: true, mode: 0o700 });
  // chat pks and message ids must stay stable between syncs (`read <pk>`, brief state)
  const idFile = `${OUT}/ids.json`;
  const ids = existsSync(idFile) ? JSON.parse(readFileSync(idFile, "utf8")) : { next: 1, map: {} };
  const idOf = (key) => (ids.map[key] ??= ids.next++);

  const open = (name, schema) => {
    rmSync(`${OUT}/${name}.tmp`, { force: true });
    const db = new DatabaseSync(`${OUT}/${name}.tmp`);
    db.exec(schema + "; begin");
    const insert = (table, row) => db.prepare(`insert or replace into ${table} (${Object.keys(row)}) values (${Object.keys(row).map(() => "?")})`).run(...Object.values(row).map((v) => (Number.isInteger(v) ? BigInt(v) : v))); // node binds plain numbers as REAL
    const done = () => { db.exec("commit"); db.close(); renameSync(`${OUT}/${name}.tmp`, `${OUT}/${name}`); };
    return { insert, done };
  };

  const chat = open("ChatStorage.sqlite", `
    create table ZWACHATSESSION (Z_PK integer primary key, ZPARTNERNAME, ZCONTACTJID, ZSESSIONTYPE, ZUNREADCOUNT, ZARCHIVED, ZLASTMESSAGEDATE, ZFLAGS, ZREMOVED, ZHIDDEN);
    create table ZWACHATPUSHCONFIG (ZJID, ZMUTEDUNTIL);
    create table ZWAMESSAGE (Z_PK integer primary key, ZCHATSESSION, ZMESSAGETYPE, ZISFROMME, ZMESSAGEDATE, ZTEXT, ZFROMJID, ZSTANZAID, ZGROUPMEMBER, ZMEDIAITEM, ZMESSAGEINFO);
    create index m_chat on ZWAMESSAGE (ZCHATSESSION, ZMESSAGEDATE);
    create index m_sid on ZWAMESSAGE (ZSTANZAID);
    create table ZWAGROUPMEMBER (Z_PK integer primary key, ZMEMBERJID);
    create table ZWAMEDIAITEM (Z_PK integer primary key, ZTITLE, ZVCARDNAME, ZMOVIEDURATION, ZMETADATA, ZMEDIALOCALPATH);
    create table ZWAMESSAGEINFO (Z_PK integer primary key, ZRECEIPTINFO);
    create table ZWAPROFILEPUSHNAME (ZJID, ZPUSHNAME)`);
  const contacts = open("ContactsV2.sqlite", "create table ZWAADDRESSBOOKCONTACT (ZFULLNAME, ZBUSINESSNAME, ZWHATSAPPID, ZLID, ZPHONENUMBER)");

  // my own row goes first: wa_db.me_ids() takes the first row matching my number to find my lid
  if (data.me.pn) contacts.insert("ZWAADDRESSBOOKCONTACT", { ZFULLNAME: null, ZBUSINESSNAME: null, ZWHATSAPPID: `${data.me.pn}@c.us`, ZLID: data.me.lid ? `${data.me.lid}@lid` : null, ZPHONENUMBER: data.me.pn });
  for (const [jid, p] of Object.entries(data.people)) {
    if (p.push) chat.insert("ZWAPROFILEPUSHNAME", { ZJID: jid, ZPUSHNAME: p.push });
    // saved or business name first; with neither and no push name, show the phone number rather than the opaque lid
    const full = p.name || p.biz || (!p.push && p.phone ? "+" + p.phone : null);
    if (full) contacts.insert("ZWAADDRESSBOOKCONTACT", { ZFULLNAME: full, ZBUSINESSNAME: p.biz, ZWHATSAPPID: jid, ZLID: null, ZPHONENUMBER: p.phone });
  }

  const members = new Map();
  let total = 0;
  for (const c of data.chats) {
    const pk = idOf(c.jid);
    chat.insert("ZWACHATSESSION", {
      Z_PK: pk, ZPARTNERNAME: c.name, ZCONTACTJID: c.jid, ZSESSIONTYPE: c.community ? 4 : c.group ? 1 : 0, ZUNREADCOUNT: c.unread,
      ZARCHIVED: +c.archived, ZLASTMESSAGEDATE: c.t - EPOCH, ZFLAGS: c.unsaved ? 0x4000000 : 0, ZREMOVED: 0, ZHIDDEN: 0,
    });
    if (c.muted) chat.insert("ZWACHATPUSHCONFIG", { ZJID: c.jid, ZMUTEDUNTIL: (c.muted < 0 ? 4e9 : c.muted) - EPOCH });
    const sids = new Set(c.rows.map((m) => m.sid));
    for (const m of c.rows) {
      const id = idOf(m.key);
      total++;
      if (m.author && !members.has(m.author)) {
        members.set(m.author, idOf("member:" + m.author));
        chat.insert("ZWAGROUPMEMBER", { Z_PK: members.get(m.author), ZMEMBERJID: m.author });
      }
      const meta = [];
      if (m.quoted) {
        meta.push(field(5, m.quoted.sid));
        if (m.quoted.from) meta.push(field(6, m.quoted.from));
        // quoted message older than what is loaded: keep a hidden stub (system type, date 0) so the reply has context
        if (!sids.has(m.quoted.sid)) {
          sids.add(m.quoted.sid);
          chat.insert("ZWAMESSAGE", { Z_PK: idOf(`stub:${c.jid}:${m.quoted.sid}`), ZCHATSESSION: pk, ZMESSAGETYPE: 6, ZISFROMME: +m.quoted.me, ZMESSAGEDATE: -EPOCH, ZTEXT: m.quoted.text, ZSTANZAID: m.quoted.sid });
        }
      }
      if (m.link) meta.push(field(19, field(6, Buffer.concat([field(1, m.link), field(6, m.linkTitle)]))));
      let path = null;
      if (data.media[m.key]) {
        path = `${id}.jpg`;
        writeFileSync(`${OUT}/Message/${path}`, Buffer.from(data.media[m.key], "base64"), { mode: 0o600 });
      }
      chat.insert("ZWAMEDIAITEM", { Z_PK: id, ZTITLE: m.caption || null, ZVCARDNAME: m.vcard, ZMOVIEDURATION: m.duration, ZMETADATA: meta.length ? Buffer.concat(meta) : null, ZMEDIALOCALPATH: path });
      if (m.reactions.length) chat.insert("ZWAMESSAGEINFO", { Z_PK: id, ZRECEIPTINFO: field(7, Buffer.concat(m.reactions.map((e) => field(1, field(3, e))))) });
      chat.insert("ZWAMESSAGE", {
        Z_PK: id, ZCHATSESSION: pk, ZMESSAGETYPE: typeCode(m), ZISFROMME: +m.me, ZMESSAGEDATE: m.t - EPOCH, ZTEXT: m.text || null,
        ZFROMJID: c.jid, ZSTANZAID: m.sid, ZGROUPMEMBER: members.get(m.author) ?? null, ZMEDIAITEM: id, ZMESSAGEINFO: m.reactions.length ? id : null,
      });
    }
  }
  chat.done();
  contacts.done();
  writeFileSync(idFile, JSON.stringify(ids), { mode: 0o600 });
  writeFileSync(`${OUT}/Library/Preferences/group.net.whatsapp.WhatsApp.shared.plist`,
    `<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict><key>OwnJabberID</key><string>${data.me.pn || ""}@s.whatsapp.net</string></dict></plist>`, { mode: 0o600 });
  return total;
}

// ---------------------------------------------------------------- main
process.umask(0o077);
const browser = await connect();
// `read <pk|name>` needs that chat's history: resolve it to a jid using the ids from the previous sync
let wantJid = null;
if (wantChat && existsSync(`${OUT}/ChatStorage.sqlite`)) {
  const db = new DatabaseSync(`${OUT}/ChatStorage.sqlite`, { readOnly: true });
  const rows = db.prepare("select Z_PK pk, ZCONTACTJID jid, ZPARTNERNAME name from ZWACHATSESSION").all();
  const k = wantChat.toLowerCase();
  wantJid = (rows.find((r) => String(r.pk) === k) || rows.find((r) => r.name?.toLowerCase() === k) || rows.find((r) => r.name?.toLowerCase().includes(k)))?.jid || null;
  db.close();
}
const data = JSON.parse(await browser.evaluate(`(${collect})(${JSON.stringify({ since, wantJid, wantLast })})`));
browser.close();
const total = write(data);
console.error(`wa_sync: ${data.chats.length} chats, ${total} messages`);
process.exit(0);
