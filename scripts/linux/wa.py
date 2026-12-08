"""Linux: `send` and `mark-read`, done in the WhatsApp Web window by wa_web.mjs. Run via ../wa.py."""
import json, os, subprocess, sys

HERE = os.path.dirname(os.path.realpath(__file__))
SCRIPTS = os.path.dirname(HERE)


def main():
    a = sys.argv[1:]

    def web(*args):
        r = subprocess.run(["node", os.path.join(HERE, "wa_web.mjs"), *args], capture_output=True, text=True, timeout=140)
        if r.returncode:
            sys.exit(r.stderr.strip() or "wa_web failed")
        return json.loads(r.stdout)

    if a[:1] == ["send"] and len(a) >= 3:
        expect = a[a.index("--expect") + 1] if "--expect" in a else a[1]
        print(web("send", a[1], a[2], expect))
    elif a[:1] == ["mark-read"]:
        sys.path.insert(0, SCRIPTS)
        import wa_db
        out = subprocess.run([sys.executable, os.path.join(SCRIPTS, "wa_db.py"), "readable"], capture_output=True, text=True)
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


if __name__ == "__main__":
    main()
