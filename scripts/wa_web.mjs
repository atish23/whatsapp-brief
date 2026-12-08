#!/usr/bin/env node
// Linux actions in the WhatsApp Web window (called by wa.py). Prints one JSON object.
//   wa_web.mjs send <search> <one-line text> <expected header>
//   wa_web.mjs mark-read '[{"jid":..,"name":..,"unread":N}]'
import { connect, die, sleep } from "./wa_cdp.mjs";

const [cmd, ...args] = process.argv.slice(2);

// ---------------------------------------------------------------- code that runs inside the page
function findChat(search) {
  const C = window.require("WAWebCollections"), Me = window.require("WAWebUserPrefsMeUser");
  const mine = [Me.getMaybeMeLidUser()?.user, Me.getMaybeMePnUser()?.user];
  const norm = (s) => (s || "").replace(/[‎‏⁨⁩‪-‮]/g, "").replace(/\s+/g, " ").trim().toLowerCase();
  const key = (s) => (/^\+[\d ()-]+$/.test(norm(s)) ? norm(s).replace(/[^\d+]/g, "") : norm(s)); // numbers: ignore spacing
  const chats = C.Chat.getModelsArray().filter((c) => ["c.us", "lid", "g.us"].includes(c.id.server) && !c.isLocked);
  const names = (c) => [key(c.formattedTitle), ...(mine.includes(c.id.user) ? ["you"] : [])];
  const q = key(search);
  let hits = chats.filter((c) => names(c).includes(q));
  if (!hits.length) hits = chats.filter((c) => names(c).some((n) => n.includes(q)));
  return { hits, names, key };
}

async function openChat({ search, expect }) {
  const { hits, names, key } = findChat(search);
  if (hits.length !== 1) return { why: `${hits.length || "no"} chats match ${JSON.stringify(search)}: ${hits.slice(0, 10).map((c) => c.formattedTitle).join("; ")}` };
  const chat = hits[0];
  if (!names(chat).includes(key(expect))) return { why: `header ${JSON.stringify(chat.formattedTitle)} != expected ${JSON.stringify(expect)}; nothing typed` };
  await window.require("WAWebCmd").Cmd.openChatBottom({ chat });
  await new Promise((r) => setTimeout(r, 1500)); // let a saved draft appear in the composer
  return { jid: chat.id._serialized, title: chat.formattedTitle };
}

// state of the composer, only if the chat we mean is still the open one
function composer(jid) {
  const chat = window.require("WAWebCollections").Chat.getModelsArray().find((c) => c.active);
  const box = document.querySelector('#main footer [contenteditable="true"]');
  if (chat?.id._serialized !== jid || !box) return null;
  box.focus();
  const read = (n) => (n.nodeType === 3 ? n.data : n.nodeName === "IMG" ? n.alt : [...n.childNodes].map(read).join(""));
  return { text: read(box).replace(/ /g, " ").replace(/\n+$/, "") };
}

function pressSend(jid) {
  const chat = window.require("WAWebCollections").Chat.getModelsArray().find((c) => c.active);
  const button = document.querySelector('#main footer button[aria-label="Send"]');
  if (chat?.id._serialized !== jid || !button) return null;
  const before = chat.msgs.getModelsArray().map((m) => m.id._serialized);
  button.click();
  return before;
}

async function confirmSent({ jid, text, before }) {
  const chat = window.require("WAWebCollections").Chat.getModelsArray().find((c) => c.id._serialized === jid);
  const seen = new Set(before);
  for (let i = 0; i < 30; i++) {
    await new Promise((r) => setTimeout(r, 500));
    const m = chat.msgs.getModelsArray().find((m) => !seen.has(m.id._serialized) && m.id.fromMe && m.body?.trim() === text.trim());
    if (m && m.ack >= 1) return "sent";
    if (m && i === 29) return "pending";
  }
  return "missing";
}

async function closeChat(jid) {
  const chat = window.require("WAWebCollections").Chat.getModelsArray().find((c) => c.id._serialized === jid);
  if (chat?.active) await window.require("WAWebCmd").Cmd.closeChat(chat);
}

async function markRead(wanted) {
  const C = window.require("WAWebCollections"), Cmd = window.require("WAWebCmd").Cmd;
  const out = { marked: [], failed: [] };
  for (const w of wanted) {
    const chat = C.Chat.getModelsArray().find((c) => c.id._serialized === w.jid);
    // a message that arrived since the check has not been briefed: leave the chat unread
    if (!chat || chat.unreadCount !== w.unread) { out.failed.push(`${w.name} (changed since the check)`); continue; }
    Cmd.markChatUnread(chat, false); // the chat list's "Mark as read"; does not open the chat
    for (let i = 0; i < 20 && chat.unreadCount !== 0; i++) await new Promise((r) => setTimeout(r, 250));
    (chat.unreadCount === 0 ? out.marked : out.failed).push(w.name);
  }
  return out;
}

// ---------------------------------------------------------------- main
async function send(browser, [search, text, expect]) {
  if (!search || !text?.trim() || !expect) die("usage: send <search> <one-line text> <expected header>");
  if (/[\r\n]/.test(text)) return { ok: false, why: "multi-line text not supported; send one line" };
  const inPage = (fn, arg) => browser.evaluate(`(() => { ${findChat}; return (${fn})(${JSON.stringify(arg)}); })()`);
  const chat = await inPage(openChat, { search, expect });
  if (chat.why) return { ok: false, why: chat.why };
  try {
    const empty = await inPage(composer, chat.jid);
    if (!empty) return { ok: false, why: "chat did not open; nothing typed" };
    if (empty.text) return { ok: false, why: "composer already has a draft; not touching it" };
    await browser.send("Input.insertText", { text });
    await sleep(800);
    const typed = await inPage(composer, chat.jid);
    const before = typed?.text === text ? await inPage(pressSend, chat.jid) : null;
    if (!before) {
      if (await inPage(composer, chat.jid)) {
        await browser.send("Input.dispatchKeyEvent", { type: "keyDown", commands: ["selectAll"] });
        for (const type of ["keyDown", "keyUp"]) await browser.send("Input.dispatchKeyEvent", { type, key: "Backspace", code: "Backspace", windowsVirtualKeyCode: 8 });
      }
      return { ok: false, why: `read-back mismatch or no Send button (${JSON.stringify(typed?.text ?? null)}); cleared, NOT sent` };
    }
    const state = await inPage(confirmSent, { jid: chat.jid, text, before });
    if (state === "sent") return { ok: true, chat: chat.title, sent: text };
    return { ok: false, why: state === "pending" ? "queued but not yet accepted by the server; check the app, do NOT resend" : "Send pressed but message not seen; check the app before retrying" };
  } finally {
    await inPage(closeChat, chat.jid); // an open chat would silently mark new messages read
  }
}

const browser = await connect();
const result = cmd === "send" ? await send(browser, args)
  : cmd === "mark-read" ? await browser.evaluate(`(${markRead})(${args[0]})`)
  : die("commands: send, mark-read");
browser.close();
console.log(JSON.stringify(result));
process.exit(0);
