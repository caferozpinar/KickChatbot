"""Dikkat akışı simülasyonu: bir kanalın geçmiş yayınını kayıttan, ayarlanabilir hızla oynatır.
Kullanım: python3 experiments/dikkat/sim.py [kanal] [--port 8795]   (son yayın)
Veritabanına yalnızca okuma için bağlanır, hiçbir şey yazmaz ve Kick'e bağlanmaz."""
import datetime, http.server, json, os, pathlib, re, sqlite3, sys, threading, urllib.parse

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from bot import dikkat, risk

DATA = pathlib.Path(os.environ.get("KICK_BOT_DATA") or pathlib.Path.home() / ".local/share/kick-bot")
ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
SLUG = ARGS[0].lower() if ARGS else sys.exit("Kanal adı gerekli: python3 experiments/dikkat/sim.py <kanal>")
PORT = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 8795
HERE = pathlib.Path(__file__).parent
LABELS = DATA / "dikkat-etiketler.json"  # sohbet mesajı içerdiği için repoda değil
SKIP = DATA / "dikkat-istisna.txt"  # sicili olsa da Dikkat'e düşmeyecek isimler, satır başına bir isim (kullanıcı adı: repoda değil)


def skip_names():
    return {s.strip().lstrip("@").lower() for s in SKIP.read_text(encoding="utf-8").splitlines() if s.strip()} if SKIP.exists() else set()


def ro(name):
    con = sqlite3.connect(f"file:{DATA / name}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def last_stream(con, before=None):
    """Son yayın (before verilirse o andan önceki son yayın): saatte en az 300 mesaj olan en son kesintisiz saatler."""
    hours = [r[0] for r in con.execute("SELECT CAST(at/3600 AS INT) h FROM messages WHERE imported=0 GROUP BY h HAVING COUNT(*) >= 300 ORDER BY h")
             if before is None or r[0] * 3600 <= before]
    if not hours:
        raise SystemExit("Yayın bulunamadı (saatte 300+ mesaj olan saat yok)")
    end = start = hours[-1]
    while start - 1 in hours:
        start -= 1
    return start * 3600 - 1800, end * 3600 + 5400  # yarım saat önce, bitişten sonra yarım saat


def build(cfg, skip=(), before=None):
    con = ro(f"bot-{SLUG}.db")
    t0, t1 = last_stream(con, before)
    counts = {r[0]: r[1] for r in con.execute("SELECT user_id, COUNT(*) FROM messages WHERE at < ? GROUP BY user_id", (t0,))}
    acts = "action IN ('delete', 'sil', 'timeout', 'ban')"
    records = {r[0]: r[1] for r in con.execute(f"SELECT user_id, COUNT(*) FROM violations WHERE at < ? AND {acts} GROUP BY user_id", (t0,))}
    later = [(r["at"], r["user_id"]) for r in con.execute(f"SELECT at, user_id FROM violations WHERE at BETWEEN ? AND ? AND {acts} ORDER BY at", (t0, t1))]
    try:
        k = ro("kicklog.db")
        flagged = {r[0].lower() for r in k.execute("SELECT username FROM watchlist")}
    except sqlite3.Error:
        flagged = set()
    c = {**dikkat.DEFAULTS, **cfg}
    model, info = None, "risk modeli yok (veri klasöründe dikkat-etiketler.json yok)"
    if LABELS.exists():  # oynatılan yayının mesajları eğitime alınmaz: model onları ilk kez görüyormuş gibi ölçülür
        stream = {dikkat.key(r[0] or "")[0] for r in con.execute("SELECT content FROM messages WHERE at BETWEEN ? AND ?", (t0, t1))}
        model, n, pos = risk.from_labels(LABELS, dikkat.key, stream)
        info = f"risk modeli: {n} etiketli örnekle eğitildi ({pos} ihlal); bu yayının mesajları eğitimde yok, senin düzeltmelerin hariç"
    w = dikkat.Watch(c, counts, records, flagged, skip, *dikkat.history(con.execute("SELECT content, user_id FROM messages WHERE at < ?", (t0,)), c["common_users"]), model=model, streamer=SLUG)
    out, vi = [], 0
    for r in con.execute("SELECT at, user_id, username, content, exempt, deleted, identity FROM messages WHERE imported=0 AND at BETWEEN ? AND ? ORDER BY at", (t0, t1)):
        while vi < len(later) and later[vi][0] <= r["at"]:  # yayın sırasında gelen ceza o andan sonra sicile yazılır
            w.records[later[vi][1]] += 1
            vi += 1
        f = w.feed(dict(r))
        try:
            color = (json.loads(r["identity"] or "null") or {}).get("color")
        except ValueError:
            color = None
        out.append({"at": r["at"], "u": r["username"], "c": r["content"], "col": color, "mod": bool(r["exempt"]),
                    "del": bool(r["deleted"]), **f})
    return {"slug": SLUG, "from": t0, "to": t1, "cfg": w.c, "skip": sorted(skip), "model": info, "messages": out}


_labels = threading.Lock()


def teach(text, label):
    """Düzeltme: mesaj riskli ('R') ya da risksiz ('0'). Aynı metin varsa etiketi değişir, yoksa eklenir."""
    with _labels:
        rows = json.load(open(LABELS, encoding="utf-8")) if LABELS.exists() else []
        row = next((r for r in rows if r["text"] == text), None)
        if row is None:
            rows.append(row := {"text": text, "src": "sim"})
        row.update(label=label, by="user")
        tmp = LABELS.with_suffix(".tmp")
        tmp.write_text(json.dumps(rows, ensure_ascii=False, indent=0), encoding="utf-8")
        os.replace(tmp, LABELS)
        return sum(r.get("by") == "user" for r in rows)


class H(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/label" or self.headers.get("Host", "").split(":")[0] not in ("localhost", "127.0.0.1"):
            return self.send_error(404)
        b = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if not isinstance(b.get("text"), str) or b.get("label") not in ("0", "R"):
            return self.send_error(400)
        body = json.dumps({"user": teach(b["text"], b["label"])}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        if url.path == "/":
            body, kind = (HERE / "index.html").read_bytes(), "text/html; charset=utf-8"
        elif url.path == "/data":
            q = urllib.parse.parse_qs(url.query)
            cfg = {k: int(v[0]) for k, v in q.items() if k in dikkat.DEFAULTS and v[0].isdigit()}
            if "skip" in q:  # sayfadan kaydedildi
                SKIP.write_text("\n".join(s.strip().lstrip("@") for s in q["skip"][0].split(",") if s.strip()) + "\n", encoding="utf-8")
            body, kind = json.dumps(build(cfg, skip_names()), ensure_ascii=False).encode(), "application/json"
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    t0, t1 = last_stream(ro(f"bot-{SLUG}.db"))
    print(f"{SLUG}: {datetime.datetime.fromtimestamp(t0):%d.%m %H:%M} - {datetime.datetime.fromtimestamp(t1):%d.%m %H:%M}")
    print(f"Aç: http://localhost:{PORT}/")
    http.server.ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
