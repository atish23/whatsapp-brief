// Shared by wa_sync.mjs and wa_web.mjs: WhatsApp Web in its own browser profile, driven over a DevTools port on 127.0.0.1.
import { spawn, execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, rmSync } from "node:fs";

const PROFILE = process.env.WA_PROFILE || `${process.env.HOME}/.local/share/whatsapp-brief/chrome-profile`;
const URL_ = "https://web.whatsapp.com/";
const READY = `(() => { try { return window.require('WAWebCollections').Chat.getModelsArray().length } catch { return -1 } })()`;
export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
export const die = (why) => { console.error(`whatsapp web: ${why}`); process.exit(1); };

// ---------------------------------------------------------------- browser
async function findPage() {
  try {
    const port = readFileSync(`${PROFILE}/DevToolsActivePort`, "utf8").split("\n")[0];
    const tabs = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    return tabs.find((t) => t.type === "page" && t.url.startsWith(URL_)) || null;
  } catch { return null; }
}

function launch() {
  const bin = ["google-chrome-stable", "google-chrome", "chromium", "brave"].find((b) => {
    try { execFileSync("which", [b], { stdio: "ignore" }); return true; } catch { return false; }
  }) || die("no Chrome/Chromium/Brave found");
  mkdirSync(PROFILE, { recursive: true, mode: 0o700 });
  rmSync(`${PROFILE}/DevToolsActivePort`, { force: true });
  spawn(bin, [`--user-data-dir=${PROFILE}`, "--remote-debugging-port=0", "--no-first-run", "--no-default-browser-check", `--app=${URL_}`],
    { detached: true, stdio: "ignore" }).unref();
}

export async function connect() {
  let page = await findPage();
  if (!page) {
    launch();
    for (let i = 0; i < 40 && !(page = await findPage()); i++) await sleep(500);
  }
  if (!page) die("could not open WhatsApp Web (is its window open without the debugging port? close it and rerun)");
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((ok, no) => { ws.onopen = ok; ws.onerror = no; });
  let id = 0;
  const pending = new Map();
  ws.onmessage = (e) => { const m = JSON.parse(e.data); pending.get(m.id)?.(m); pending.delete(m.id); };
  ws.onclose = () => die("browser closed during sync");
  const send = (method, params) => new Promise((ok, no) => {
    pending.set(++id, (m) => (m.error ? no(new Error(m.error.message)) : ok(m.result)));
    ws.send(JSON.stringify({ id, method, params }));
  });
  const evaluate = async (expression) => {
    const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description);
    return r.result.value;
  };
  // wait until logged in and the chat list has stopped growing
  let last = -1, stable = 0;
  for (const end = Date.now() + 90_000; stable < 2; await sleep(1500)) {
    const n = await evaluate(READY);
    stable = n > 0 && n === last ? stable + 1 : 0;
    last = n;
    if (Date.now() > end) die(n <= 0 ? "WhatsApp Web is not logged in: scan the QR code in its window, then rerun" : "chat list is still syncing; rerun in a minute");
  }
  return { evaluate, send, close: () => { ws.onclose = null; ws.close(); } };
}
