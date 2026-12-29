"""SQLite: gelen mesajlar, kalıcı sayaçlar ve kanıtlı ihlal/inceleme kaydı. Her kanalın kendi dosyası vardır."""
import json, sqlite3, threading, time

from . import CFG, DATA, current

_cons = {}  # kanal adı -> (dosya yolu, bağlantı); her kanalın kendi dosyası vardır
_forced = {}  # kanal adı -> testlerin verdiği yol
_lock = threading.Lock()

_SCHEMA = """
    CREATE TABLE IF NOT EXISTS messages(
        id TEXT PRIMARY KEY, at REAL, user_id INTEGER, username TEXT, content TEXT, exempt INTEGER);
    CREATE TABLE IF NOT EXISTS counters(
        user_id INTEGER, rule TEXT, count INTEGER, at REAL, PRIMARY KEY(user_id, rule));
    CREATE TABLE IF NOT EXISTS violations(
        id INTEGER PRIMARY KEY, at REAL, user_id INTEGER, username TEXT, rule TEXT, count INTEGER,
        action TEXT, detail TEXT, evidence TEXT, status TEXT, notes TEXT DEFAULT '');
    CREATE TABLE IF NOT EXISTS examples(text TEXT PRIMARY KEY, label TEXT, note TEXT, at REAL);
    CREATE TABLE IF NOT EXISTS status(user_id INTEGER PRIMARY KEY, state TEXT, until REAL);
    CREATE INDEX IF NOT EXISTS messages_user ON messages(user_id);
    CREATE INDEX IF NOT EXISTS messages_at ON messages(at);
    CREATE INDEX IF NOT EXISTS violations_user ON violations(user_id);
"""


def _con():
    """Bağlamdaki kanalın veritabanı. Yazdırma modu değişince o kanalın dosyası değişir (denemeler gerçek sayaçları kirletmesin)."""
    slug = current()
    path = _forced.get(slug) or str(DATA / f"bot-{slug or 'kurulum'}.db{'.test' if CFG['dry_run'] else ''}")
    got = _cons.get(slug)
    if got and got[0] == path:
        return got[1]
    if got:
        got[1].close()
    con = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    con.row_factory = sqlite3.Row
    # shortcut: messages tablosu sınırsız büyür, dosya rahatsız edecek boyuta gelirse eski satırları silen bir temizlik ekle
    con.executescript(_SCHEMA)
    cols = [c["name"] for c in con.execute("PRAGMA table_info(messages)")]
    if "deleted" not in cols:  # eski veritabanı
        con.execute("ALTER TABLE messages ADD COLUMN deleted INTEGER DEFAULT 0")
    if "identity" not in cols:
        con.execute("ALTER TABLE messages ADD COLUMN identity TEXT")
    if "imported" not in cols:  # kicklog'dan çekilen eski mesajlar: chat penceresinde ve model bağlamında görünmez
        con.execute("ALTER TABLE messages ADD COLUMN imported INTEGER DEFAULT 0")
    if "reply" not in cols:  # cevap mesajıysa cevaplanan mesaj: JSON {id, username, content}
        con.execute("ALTER TABLE messages ADD COLUMN reply TEXT")
    if "at" not in [c["name"] for c in con.execute("PRAGMA table_info(counters)")]:  # eski veritabanı
        con.execute("ALTER TABLE counters ADD COLUMN at REAL")
        con.execute("UPDATE counters SET at=?", (time.time(),))
    _cons[slug] = (path, con)
    return con


def init(path=None):
    """Bağlamdaki kanalın veritabanını açar. path verilirse (testler) o dosya kullanılır; ':memory:' her seferinde sıfırdan açılır."""
    with _lock:
        if path:
            _forced[current()] = path
            if path == ":memory:" and current() in _cons:
                _cons.pop(current())[1].close()
        _con()


def _q(sql, *args):
    with _lock:
        return _con().execute(sql, args).fetchall()


def add_message(mid, user_id, username, content, exempt, identity=None, reply=None):
    """False dönerse mesaj daha önce işlenmiştir. identity: chat penceresi için renk ve rozetler (JSON); reply: cevaplanan mesaj (JSON)."""
    with _lock:
        return _con().execute("INSERT OR IGNORE INTO messages(id, at, user_id, username, content, exempt, identity, reply) VALUES(?,?,?,?,?,?,?,?)",
                            (mid, time.time(), user_id, username, content, int(exempt), identity, reply)).rowcount == 1


def import_messages(rows):
    """Dışarıdan (kicklog) çekilen mesajlar: [(id, user_id, username, content, deleted, at, identity, reply)]. Zaten kayıtlı olanlar
    atlanır; eklenen sayısı döner. Chat penceresinin ilk yüklemesinde görünür, model bağlamına ve kural kontrollerine girmez."""
    with _lock:
        con = _con()
        before = con.total_changes
        con.executemany("INSERT OR IGNORE INTO messages(id, at, user_id, username, content, exempt, deleted, imported, identity, reply) VALUES(?,?,?,?,?,0,?,1,?,?)",
                        [(mid, at, uid, name, text, int(deleted), idt, rep) for mid, uid, name, text, deleted, at, idt, rep in rows])
        return con.total_changes - before


def message_count(user_id):
    return _q("SELECT COUNT(*) c FROM messages WHERE user_id=?", user_id)[0]["c"]


def is_first(user_id, mid):
    """Mesaj, kullanıcının bu kanaldaki ilk mesajı mı (art arda yazılanlar sırada beklerken de doğru)."""
    return _q("SELECT id FROM messages WHERE user_id=? ORDER BY at, rowid LIMIT 1", user_id)[0]["id"] == mid


def mark_deleted(mid):
    _q("UPDATE messages SET deleted=1 WHERE id=?", mid)


def rate(minutes=5):
    """Son dakikalarda dakika başına düşen mesaj; muaf olanlar (bot, moderatör) sayılmaz."""
    rows = _q("SELECT COUNT(*) n FROM (SELECT at, exempt, imported FROM messages ORDER BY rowid DESC LIMIT 2000) WHERE at > ? AND exempt=0 AND imported=0",
              time.time() - minutes * 60)
    return rows[0]["n"] / minutes


def feed(after=0, n=150):
    """Chat penceresi: 'after' sırasından sonraki mesajlar, eskiden yeniye; after 0 ise son n mesaj.
    deleted: silinme bilgisi sonradan gelebilir, son 300 mesajdan silinenlerin id'leri de döner."""
    cols = "rowid seq, id, at, user_id, username, content, exempt, deleted, identity, reply"
    if after:  # yeni gelenler: kicklog'dan sonradan eklenen eski mesajlar yeni gibi görünmesin
        rows = _q(f"SELECT {cols} FROM messages WHERE rowid > ? AND imported=0 ORDER BY rowid DESC LIMIT ?", after, n)
    else:  # ilk yükleme: kicklog'dan eklenenlerle birlikte zamana göre son n mesaj
        rows = _q(f"SELECT {cols} FROM messages ORDER BY at DESC LIMIT ?", n)
    gone = _q("SELECT id FROM (SELECT id, deleted FROM messages ORDER BY rowid DESC LIMIT 300) WHERE deleted=1")
    top = _q("SELECT COALESCE(MAX(rowid), 0) m FROM messages")[0]["m"]  # yazdırma modu değişince dosya değişir, sıra geri gidebilir
    return {"messages": [{**r, "reply": reply(r)} for r in map(dict, rows[::-1])], "deleted": [r["id"] for r in gone], "max": top}


def review_marks(hours=6):
    """Chat penceresinin renkleri: son saatlerde incelemeye düşen mesajlar {mesaj id: 'hedefli' | 'bot' | 'kelime'}.
    Yasaklı kelimenin işlemi 'dikkat' ise mesaj silinmez, 'kelime' (yeşil) olarak işaretlenir.
    Hedefli kelimede karar sana kalmışsa action 'inceleme'; reklam botunda eski kullanıcı ban yerine incelemeye düşer (action 'delete').
    Kanıtın son mesajı, kararın verildiği mesajdır."""
    out = {}
    for r in _q("SELECT rule, evidence FROM violations WHERE at > ? AND ((rule = 'hedefli' AND action = 'inceleme') OR (rule = 'bot' AND action = 'delete')"
                " OR (rule = 'blacklist' AND action = 'dikkat'))", time.time() - hours * 3600):
        ev = json.loads(r["evidence"] or "[]")
        if ev:
            out[ev[-1]["id"]] = "kelime" if r["rule"] == "blacklist" else r["rule"]
    return out


def punishments(kinds, before, n):
    """Yayın değerlendirme (ceza incelemesi): before anından eski, yeniden eskiye en çok n kayıt.
    ban/timeout: kişinin o andan önceki son 5 mesajı (kanalda mesajı yoksa ceza kaydındaki kendi mesajları, at'siz);
    silinen: silinmiş her mesaj tek kayıt. Sadakat ödülü timeout'u ceza değildir, alınmaz.
    shortcut: imleç yalnızca zamana bakar, aynı saniye-altı anda iki kayıt varsa biri atlanabilir; sorun olursa (at, id)'ye geç."""
    out = []
    acts = [k for k in kinds if k in ("ban", "timeout")]
    if acts:
        for v in _q(f"SELECT id, at, user_id, username, rule, action, detail, evidence FROM violations WHERE action IN ({','.join('?' * len(acts))}) "
                    "AND rule != 'odul' AND at < ? ORDER BY at DESC LIMIT ?", *acts, before, n):
            msgs = [dict(m) for m in _q("SELECT id, at, content, deleted FROM messages WHERE user_id = ? AND at <= ? ORDER BY at DESC LIMIT 5",
                                         v["user_id"], v["at"] + 1)][::-1]
            if not msgs:
                msgs = [{"id": m["id"], "at": None, "content": m["content"], "deleted": 0}
                        for m in json.loads(v["evidence"] or "[]") if m.get("user_id") == v["user_id"]][-5:]
            out.append({"kind": v["action"], "vid": v["id"], "at": v["at"], "username": v["username"], "rule": v["rule"], "detail": v["detail"], "messages": msgs})
    if "delete" in kinds:
        for m in _q("SELECT id, at, username, content, deleted FROM messages WHERE deleted = 1 AND at < ? ORDER BY at DESC LIMIT ?", before, n):
            out.append({"kind": "delete", "vid": None, "at": m["at"], "username": m["username"], "rule": "", "detail": "",
                        "messages": [{"id": m["id"], "at": m["at"], "content": m["content"], "deleted": 1}]})
    return sorted(out, key=lambda x: -x["at"])[:n]


def punishment_counts():
    """Ceza incelemesinin sekme sayıları."""
    v = dict(_q("SELECT action, COUNT(*) FROM violations WHERE action IN ('ban', 'timeout') AND rule != 'odul' GROUP BY action"))
    return {"ban": v.get("ban", 0), "timeout": v.get("timeout", 0), "delete": _q("SELECT COUNT(*) FROM messages WHERE deleted = 1")[0][0]}


def evidence_text(vid, message_id):
    """Ceza kaydının kanıtındaki mesajın metni (mesaj kanalda kayıtlı değilse etiketlemek için)."""
    for r in _q("SELECT evidence FROM violations WHERE id = ?", vid):
        for m in json.loads(r["evidence"] or "[]"):
            if m["id"] == message_id:
                return m["content"]
    return None


_LOG_COLS = "id, at, user_id, username, content, deleted, reply"


def log_window(at, before, after):
    """Chat kayıtları: at anından önceki 'before' ve o andan itibaren 'after' mesaj, eskiden yeniye (kicklog'dan eklenenler dahil)."""
    old = _q(f"SELECT {_LOG_COLS} FROM messages WHERE at < ? ORDER BY at DESC LIMIT ?", at, before)[::-1] if before else []
    new = _q(f"SELECT {_LOG_COLS} FROM messages WHERE at >= ? ORDER BY at LIMIT ?", at, after) if after else []
    return [{**r, "reply": reply(r)} for r in map(dict, old + new)]


def log_search(text="", user="", before=None, n=100):
    """Chat kayıtlarında arama: içinde text geçen ve/veya user'ın yazdığı mesajlar, yeniden eskiye; before: bu andan eskiler.
    shortcut: LIKE yalnızca İngilizce harflerde büyük/küçük ayırt etmez ('İ'/'ı' ayrı sayılır); sorun olursa Python tarafında süz."""
    where, args = ["at < ?"], [before if before is not None else 1e12]
    if text:
        where.append("content LIKE ? ESCAPE '\\'")
        args.append("%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
    if user:
        where.append("username = ? COLLATE NOCASE")
        args.append(user)
    rows = _q(f"SELECT {_LOG_COLS} FROM messages WHERE {' AND '.join(where)} ORDER BY at DESC LIMIT ?", *args, n + 1)
    return [{**r, "reply": reply(r)} for r in map(dict, rows[:n])], len(rows) > n


def reply(m):
    """Mesaj satırındaki cevaplanan mesaj: {id, username, content} ya da None."""
    r = m["reply"] if "reply" in m.keys() else None
    return json.loads(r) if isinstance(r, str) else r


def message(mid):
    rows = _q("SELECT * FROM messages WHERE id=?", mid)
    return rows[0] if rows else None


def recent(n, user_id=None):
    """Son n mesaj, eskiden yeniye."""
    where, args = ("WHERE imported=0 AND user_id=?", (user_id, n)) if user_id is not None else ("WHERE imported=0", (n,))
    return _q(f"SELECT * FROM messages {where} ORDER BY rowid DESC LIMIT ?", *args)[::-1]


def decay():
    """Yasaklı kelime sayaçları her blacklist.decay_minutes dakikada kullanıcı başına 1 azalır (caps sayacı kendi kendine sıfırlanıyor)."""
    period = CFG["blacklist"]["decay_minutes"] * 60
    _q("""UPDATE counters SET count = MAX(count - CAST((?1 - at) / ?2 AS INTEGER), 0),
          at = at + CAST((?1 - at) / ?2 AS INTEGER) * ?2 WHERE rule = 'blacklist' AND ?1 - at >= ?2""", time.time(), period)
    _q("DELETE FROM counters WHERE count = 0")


def bump(user_id, rule):
    decay()
    return _q("""INSERT INTO counters VALUES(?,?,1,?) ON CONFLICT(user_id, rule)
                 DO UPDATE SET count=count+1 RETURNING count""", user_id, rule, time.time())[0]["count"]


def reset(user_id, rule=None):
    if rule:
        _q("DELETE FROM counters WHERE user_id=? AND rule=?", user_id, rule)
    else:
        _q("DELETE FROM counters WHERE user_id=?", user_id)


def log(user_id, username, rule, count, action, detail, evidence, status="done", at=None):
    """evidence: mesaj satırları (id, user_id, username, content). status 'open' ise inceleme kuyruğuna düşer."""
    _q("INSERT INTO violations(at,user_id,username,rule,count,action,detail,evidence,status) VALUES(?,?,?,?,?,?,?,?,?)",
       at or time.time(), user_id, username, rule, count, action, detail,
       json.dumps([{**{k: m[k] for k in ("id", "user_id", "username", "content")}, **({"reply": r} if (r := reply(m)) else {})} for m in evidence], ensure_ascii=False),
       status)


def since(user_id, after):
    """Kullanıcının after zamanından sonraki mesajları, eskiden yeniye."""
    return _q("SELECT * FROM messages WHERE imported=0 AND user_id=? AND at>? ORDER BY at", user_id, after)


def last_log(user_id, rule):
    """Kullanıcının bu kuraldan son kaydının zamanı; yoksa 0."""
    return _q("SELECT MAX(at) a FROM violations WHERE user_id=? AND rule=?", user_id, rule)[0]["a"] or 0


def last_action(user_id, action):
    """Kullanıcının bu kanaldaki son 'ban' ya da 'unban' kaydının zamanı; yoksa 0."""
    return _q("SELECT MAX(at) a FROM violations WHERE user_id=? AND action=?", user_id, action)[0]["a"] or 0


def ban_state():
    """Bu kanalda (şu an banlı olanlar, son ban kaydından sonra banı açılanlar): kullanıcı numaraları."""
    banned = {r["user_id"] for r in _q("SELECT user_id FROM status WHERE state='ban'")}
    freed = {r["user_id"] for r in _q("""SELECT user_id FROM violations GROUP BY user_id HAVING MAX(CASE WHEN action='unban' THEN at END)
                                         > COALESCE(MAX(CASE WHEN action='ban' THEN at END), 0)""")}
    return banned, freed - banned


def set_status(user_id, state, until=None):
    """Kullanıcının son bilinen durumu: 'ban', 'timeout' (until'e kadar) ya da 'open'."""
    _q("INSERT OR REPLACE INTO status VALUES(?,?,?)", user_id, state, until)


def status(user_id):
    rows = _q("SELECT state FROM status WHERE user_id=?", user_id)
    return rows[0]["state"] if rows else None


def clear_status(user_id):
    """Chate yazabildiyse banlı ya da timeout'ta değildir."""
    _q("DELETE FROM status WHERE user_id=?", user_id)


def teach(text, label, note):
    """Senin verdiğin karar: text (isimleri gizlenmiş mesaj) 'kisi' ya da 'serbest'. Aynı mesaj yeniden öğretilirse üzerine yazılır."""
    _q("INSERT OR REPLACE INTO examples VALUES(?,?,?,?)", text, label, note, time.time())


def examples():
    return _q("SELECT * FROM examples")


def _like(name):
    """Kullanıcı adında harfiyen arama deseni ('_' ve '%' joker sayılmaz)."""
    return "%" + name.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


USER_FILTERS = {  # Kullanıcılar sayfasındaki filtre: anahtar -> koşul
    "": "1", "banned": "state = 'ban'", "timeout": "state = 'timeout' AND until > CAST(strftime('%s','now') AS REAL)",
    "bans": "bans > 0", "timeouts": "timeouts > 0", "deleted": "deleted > 0", "strikes": "strikes > 0", "suspect": "suspect",
    # banı açılmış: son bandan sonra chate yazmış ya da açıldığı kaydedilmiş (panel, kicklog)
    "unbanned": "last_ban IS NOT NULL AND (COALESCE(last_msg, 0) > last_ban OR COALESCE(last_unban, 0) > last_ban)"}


BOT = "(rule = 'bot' OR COALESCE(detail, '') LIKE 'cross ban (reklam botu)%')"  # reklam botu kaydı: botun yakaladığı ya da bot diye atılan cross ban


def users(name="", kinds=(), bots=False):
    """Kullanıcı başına özet: kaç mesajı silindi, kaç timeout ve ban yedi, güncel ihlal sayacı. En son olay başta.
    kinds: USER_FILTERS anahtarları, hepsi birden (ve) sağlanmalı; başında '-' olan sağlanmamalı. bots: bütün kayıtları
    reklam botu olanlar, değilse diğerleri."""
    where = " AND ".join(f"{'NOT ' if k[0] == '-' else ''}COALESCE(({USER_FILTERS[k.lstrip('-')]}), 0)" for k in kinds if k) or "1"
    decay()
    return _q(f"""SELECT * FROM (
        SELECT v.user_id, MAX(v.username) username, MAX(v.at) last,
               SUM(v.action IN ('delete', 'sil') OR (v.rule IN ('blacklist', 'bot') AND v.action IN ('timeout', 'ban'))) deleted,
               SUM(v.action = 'timeout') timeouts, SUM(v.action = 'ban') bans, MAX(v.rule = 'takip') suspect,
               MAX(CASE WHEN v.action = 'ban' THEN v.at END) last_ban, MAX(CASE WHEN v.action = 'unban' THEN v.at END) last_unban,
               (SELECT MAX(m.at) FROM messages m WHERE m.user_id = v.user_id) last_msg,
               COALESCE((SELECT c.count FROM counters c WHERE c.user_id = v.user_id AND c.rule = 'blacklist'), 0) strikes,
               (SELECT s.state FROM status s WHERE s.user_id = v.user_id) state,
               (SELECT s.until FROM status s WHERE s.user_id = v.user_id) until
        FROM violations v GROUP BY v.user_id HAVING MAX(v.username) LIKE ? ESCAPE '\\' AND (SUM(NOT {BOT}) = 0) = ?
        ) WHERE {where} ORDER BY last DESC LIMIT 500""", _like(name), bool(bots))


def violations(n, status=None):
    """En yeniden eskiye."""
    if status:
        return _q("SELECT * FROM violations WHERE status=? ORDER BY id DESC LIMIT ?", status, n)
    return _q("SELECT * FROM violations ORDER BY id DESC LIMIT ?", n)


# Kayıtlar sayfası: kişi tek sekmededir ve sekmesini eski kaydı değil güncel durumu belirler. Banı açılan reklam botu
# sekmesinden, sonradan başka işlem gören şüpheli takipten çıkıp normale geçer.
LOG_KINDS = ("normal", "bot", "takip")
LOG_FILTERS = {  # alt filtre -> (koşul, satırda gösterilecek işlemler)
    "": ("1", ()),
    "banned": ("banned", ("ban",)), "unbanned": ("NOT banned AND (last_ban OR last_unban)", ("ban", "unban")),
    "timeout": ("timeouts", ("timeout",)), "deleted": ("deletes", ("delete", "sil")), "review": ("reviews", ("inceleme",)),
    "watching": ("phase = 'watching'", ()), "open": ("phase = 'open'", ()), "clean": ("phase = 'clean'", ())}


def log_page(skip=0, name="", n=100, kind="normal", show="", clean=(), bots=()):
    """Kayıtlar sayfası, kullanıcı başına bir satır: son kaydı (show seçiliyse o türden son işlemi) + others (kalan kayıtları),
    banned (şu an banlı mı), phase (şüpheli takipteki durumu). Gösterilen işlemi en yeni olan başta; sıra olay zamanına göre
    (kicklog'dan sonradan eklenen eski kayıt öne geçmez). skip: atlanacak kullanıcı. clean: temiz denmiş şüpheli hesaplar.
    bots: reklam botu olduğu bilinen adlar (küçük harf); banı başka moderatör atmış olsa da bot sekmesine girer."""
    where, acts = LOG_FILTERS[show]
    shown = f"action IN ({','.join(repr(a) for a in acts)})" if acts else "1"
    users = _q(f"""WITH u AS (
        SELECT v.user_id, SUM(username LIKE ? ESCAPE '\\') hit, MAX(CASE WHEN {shown} THEN at END) shown_at,
               MAX(CASE WHEN action = 'ban' THEN at END) last_ban, MAX(CASE WHEN action = 'unban' THEN at END) last_unban,
               MAX(CASE WHEN {BOT} THEN at END) last_bot, MAX(CASE WHEN rule = 'takip' THEN at END) last_takip, MAX(at) last,
               SUM(lower(username) IN (SELECT value FROM json_each(?))) named, SUM(action = 'timeout') timeouts, SUM(action IN ('delete', 'sil')) deletes, SUM(action = 'inceleme') reviews,
               SUM(rule = 'takip' AND status = 'open') waiting, SUM(rule = 'takip' AND action != 'izleme') checked,
               (SELECT MAX(m.at) FROM messages m WHERE m.user_id = v.user_id) last_msg,
               COALESCE((SELECT s.state FROM status s WHERE s.user_id = v.user_id), '') state
        FROM violations v GROUP BY v.user_id),
      b AS (SELECT *, state = 'ban' OR (last_ban IS NOT NULL AND COALESCE(last_unban, 0) <= last_ban AND COALESCE(last_msg, 0) <= last_ban) banned FROM u),
      k AS (SELECT *, CASE WHEN last_bot > COALESCE(last_unban, 0) AND (banned OR last_ban IS NULL) OR named AND banned THEN 'bot'
                           WHEN last_takip = last AND (banned OR last_ban IS NULL) THEN 'takip' ELSE 'normal' END kind FROM b),
      p AS (SELECT *, CASE WHEN kind != 'takip' OR banned THEN '' WHEN waiting THEN 'open'
                           WHEN checked OR user_id IN ({",".join(str(int(c)) for c in clean)}) THEN 'clean' ELSE 'watching' END phase FROM k)
      SELECT user_id, banned, phase FROM p WHERE hit AND kind = ? AND ({where}) ORDER BY COALESCE(shown_at, 0) DESC, user_id LIMIT ? OFFSET ?""",
               _like(name), json.dumps(list(bots)), kind, n, skip)
    rows = {u["user_id"]: [] for u in users}
    for r in _q(f"SELECT * FROM violations WHERE user_id IN ({','.join('?' * len(rows))}) ORDER BY at DESC, id DESC", *rows):
        rows[r["user_id"]].append(dict(r))
    out = []
    for u in users:
        mine = rows[u["user_id"]]
        top = next((r for r in mine if r["action"] in acts), mine[0])
        out.append({**top, "banned": bool(u["banned"]), "phase": u["phase"], "others": [r for r in mine if r is not top]})
    return out


def unbanned(name, by, at, source):
    """Kanalda banı açılan kullanıcıyı kaydeder (aynı an ikinci kez yazılmaz); son bandan sonra açıldıysa durumu temizlenir.
    Kullanıcı bu kanalda tanınmıyorsa (mesajı ya da kaydı yoksa) False."""
    u = known_user(name)
    if not u or _q("SELECT 1 FROM violations WHERE user_id=? AND action='unban' AND at=?", u["user_id"], at):
        return False
    log(u["user_id"], u["username"], source, 0, "unban", f"{by} açtı" if by else "", [], at=at)
    if at > (_q("SELECT MAX(at) a FROM violations WHERE user_id=? AND action='ban'", u["user_id"])[0]["a"] or 0):
        clear_status(u["user_id"])
    return True


def find_user(name):
    """Bu kanalda bu adla yazmış kullanıcının kimliği ve adı; yoksa None."""
    rows = _q("SELECT user_id, username FROM messages WHERE username=? COLLATE NOCASE ORDER BY rowid DESC LIMIT 1", name)
    return dict(rows[0]) if rows else None


def banned():
    """Bu kanalda şu an banlı olanların son ban kaydı. auto: reklam botu ya da şüpheli takip (sebebi zaten kayıtlı)."""
    return _q(f"""SELECT id, at, user_id, username, rule, detail, evidence, ({BOT} OR rule = 'takip') auto FROM violations
                  WHERE id IN (SELECT MAX(id) FROM violations WHERE action = 'ban' GROUP BY user_id)
                  AND user_id IN (SELECT user_id FROM status WHERE state = 'ban')""")


def user_ids(names):
    """Bu kanalda yazmış adların (küçük harf) kimlikleri: {ad: kimlik}."""
    return {r["n"]: r["user_id"] for r in _q("SELECT lower(username) n, user_id FROM messages WHERE lower(username) IN (SELECT value FROM json_each(?))",
                                              json.dumps(sorted(names)))}


def known_user(name):
    """find_user gibi; mesajı yoksa kayıtlarda (ör. hiç yazmadan banlanmış) aranır."""
    return find_user(name) or next((dict(r) for r in _q("SELECT user_id, username FROM violations WHERE username=? COLLATE NOCASE ORDER BY id DESC LIMIT 1", name)), None)


def history(user_id):
    """Kullanıcının tüm ihlal kayıtları (kanıt mesajlarıyla) ve mesaj geçmişi. Sayaç sıfırlansa da silinmez."""
    return {"violations": _q("SELECT * FROM violations WHERE user_id=? ORDER BY id DESC", user_id),
            "messages": _q("SELECT id, at, content, imported, deleted, reply FROM messages WHERE user_id=? ORDER BY at DESC", user_id)}


def violation(vid):
    rows = _q("SELECT * FROM violations WHERE id=?", vid)
    return rows[0] if rows else None


def open_count():
    return _q("SELECT COUNT(*) c FROM violations WHERE status='open'")[0]["c"]


def annotate(vid, note=None, status=None):
    """Kayda panelden alınan aksiyonu not olarak ekler ve/veya durumunu değiştirir."""
    if note:
        _q("UPDATE violations SET notes = notes || ? WHERE id=?", time.strftime("%d.%m %H:%M ") + note + "\n", vid)
    if status:
        _q("UPDATE violations SET status=? WHERE id=?", status, vid)
