"""Kicklog arşivi: kicklog.com'dan bir kez yüklenen her mesaj ve ban/timeout burada kalır (bütün kanallar, tek dosya).
Kullanıcı geçmişi önce buraya bakar; temizlik gerekirse dosya elle silinir. Kanal veritabanlarından ayrıdır:
yazdırma modu değişse de aynı dosya kullanılır."""
import json, sqlite3, threading, time

from . import DATA

_lock = threading.Lock()
_con = None
_SCHEMA = """
    CREATE TABLE IF NOT EXISTS messages(id TEXT PRIMARY KEY, channel TEXT, user_id INTEGER, username TEXT, content TEXT, deleted INTEGER, at REAL);
    CREATE INDEX IF NOT EXISTS messages_user ON messages(user_id, channel, at);
    CREATE INDEX IF NOT EXISTS messages_name ON messages(username COLLATE NOCASE);
    CREATE TABLE IF NOT EXISTS bans(id TEXT PRIMARY KEY, username TEXT, channel TEXT, at REAL, permanent INTEGER, minutes INTEGER,
        banned_by TEXT, status TEXT, unbanned_by TEXT, reason TEXT);
    CREATE INDEX IF NOT EXISTS bans_name ON bans(username COLLATE NOCASE);
    CREATE TABLE IF NOT EXISTS cross(id TEXT PRIMARY KEY, username TEXT, user_id INTEGER, channel TEXT, at REAL, banned_by TEXT,
        kind TEXT, hit TEXT, messages TEXT, status TEXT, note TEXT);
    CREATE TABLE IF NOT EXISTS suspects(user_id INTEGER PRIMARY KEY, username TEXT, info TEXT, at REAL, clean INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS scans(channel TEXT, name TEXT, me TEXT, PRIMARY KEY(channel, name));
    CREATE TABLE IF NOT EXISTS notes(username TEXT PRIMARY KEY, note TEXT, at REAL);
    CREATE TABLE IF NOT EXISTS watchlist(username TEXT PRIMARY KEY COLLATE NOCASE, at REAL);
    CREATE TABLE IF NOT EXISTS announce(channel TEXT PRIMARY KEY, mode TEXT);
    CREATE TABLE IF NOT EXISTS streams(channel TEXT, started REAL, last REAL, PRIMARY KEY(channel, started));
"""


def _q(sql, *args, many=None):
    global _con
    with _lock:
        if _con is None:
            _con = sqlite3.connect(DATA / "kicklog.db", check_same_thread=False, isolation_level=None)
            _con.row_factory = sqlite3.Row
            _con.executescript(_SCHEMA)
            if "reply" not in [c["name"] for c in _con.execute("PRAGMA table_info(messages)")]:  # eski arşiv
                _con.execute("ALTER TABLE messages ADD COLUMN reply TEXT")
        if many is not None:
            before = _con.total_changes
            _con.executemany(sql, many)
            return _con.total_changes - before
        return _con.execute(sql, args).fetchall()


def seen_live(channel, started):
    """Yayın açık görüldü: Kick'in verdiği başlangıç saatiyle kaydedilir (yeniden başlatılan yayın yeni kayıt olur)."""
    now = time.time()
    _q("INSERT INTO streams VALUES(?,?,?) ON CONFLICT(channel, started) DO UPDATE SET last = ?", channel.lower(), started, now, now)


def add_streams(channel, rows):
    """Kick'teki yayın tekrarlarından: [(başlangıç, bitiş)]. Canlıyken kaydedilmiş yayının son görülmesi geri gitmez."""
    _q("INSERT INTO streams VALUES(?,?,?) ON CONFLICT(channel, started) DO UPDATE SET last = MAX(last, excluded.last)",
       many=[(channel.lower(), a, b) for a, b in rows])


def streams(channel):
    """Kanalın kayıtlı yayınları: [[başlangıç, son görülme]], eskiden yeniye."""
    return [[r["started"], r["last"]] for r in _q("SELECT started, last FROM streams WHERE channel = ? ORDER BY started", channel.lower())]


def save_messages(rows):
    """rows: [{id, channel, user_id, username, content, deleted, at, reply}]. Yeni eklenen sayısı döner; silinme bilgisi sonradan gelirse işlenir."""
    added = _q("INSERT OR IGNORE INTO messages(id, channel, user_id, username, content, deleted, at, reply) VALUES(?,?,?,?,?,?,?,?)",
               many=[(r["id"], r["channel"].lower(), r["user_id"], r["username"], r["content"], int(r["deleted"]), r["at"], r.get("reply")) for r in rows])
    _q("UPDATE messages SET deleted=1 WHERE id=?", many=[(r["id"],) for r in rows if r["deleted"]])
    return added


def save_bans(name, bans):
    _q("INSERT OR REPLACE INTO bans VALUES(?,?,?,?,?,?,?,?,?,?)",  # durum (sürüyor/kaldırıldı) sonradan değişebilir
       many=[(b["id"], name.lower(), b["channel"], b["at"], int(b["kind"] == "ban"), b["minutes"], b["by"], b["status"], b["unbanned_by"], b["reason"])
             for b in bans if b.get("id")])


def messages(name, user_id=None):
    sql, arg = ("user_id=?", user_id) if user_id else ("username=? COLLATE NOCASE", name)
    return [dict(r) for r in _q(f"SELECT * FROM messages WHERE {sql}", arg)]


def last_messages(names):
    """Adların (küçük harf) arşivdeki son mesajı: {ad: {channel, content, at, deleted}}; mesajı olmayan ad yoktur."""
    return {r["name"]: {k: r[k] for k in ("channel", "content", "at", "deleted")} for r in _q(
        "SELECT n.value name, m.channel, m.content, MAX(m.at) at, m.deleted FROM json_each(?) n JOIN messages m ON m.username = n.value COLLATE NOCASE GROUP BY n.value",
        json.dumps(list(names)))}


def bans(name):
    return [dict(r) for r in _q("SELECT * FROM bans WHERE username=? COLLATE NOCASE", name)]


def notes():
    """Kullanıcı notları: ad (küçük harf) -> not. Bütün kanallar için tek not.
    shortcut: ada bağlı (mesajı olmayanın Kick numarası bilinmiyor), kişi adını değiştirirse not eski adda kalır."""
    return {r["username"]: r["note"] for r in _q("SELECT username, note FROM notes")}


def set_note(name, note):
    """Boş not silinir."""
    if note:
        _q("INSERT OR REPLACE INTO notes VALUES(?,?,?)", name.lower(), note, time.time())
    else:
        _q("DELETE FROM notes WHERE username=?", name.lower())


def watchlist():
    """Kara listedeki adlar, son eklenen başta.
    shortcut: notlar gibi ada bağlı, kişi adını değiştirirse yeni adı elle eklenir."""
    return [r["username"] for r in _q("SELECT username FROM watchlist ORDER BY at DESC")]


def announce_mode(channel, mode=None):
    """Kanalın duyuru modu (auto, on, off): uygulama kapanıp açılınca da kalır. mode verilirse kaydeder."""
    if mode:
        _q("INSERT OR REPLACE INTO announce VALUES(?,?)", channel, mode)
    return next((r["mode"] for r in _q("SELECT mode FROM announce WHERE channel=?", channel)), "auto")


def set_watched(name, on):
    if on:
        _q("INSERT OR IGNORE INTO watchlist VALUES(?,?)", name, time.time())
    else:
        _q("DELETE FROM watchlist WHERE username=?", name)


def with_notes(rows):
    """Kullanıcı satırlarına user_note ekler."""
    known = notes()
    return [{**dict(r), "user_note": known.get(r["username"].lower())} for r in rows]


def suspect(user_id):
    """Şüpheli hesap kaydı (bütün kanallar için tek liste) ya da None. clean: İnceleme'de temiz denmiş."""
    rows = _q("SELECT * FROM suspects WHERE user_id=?", user_id)
    return dict(rows[0]) if rows else None


def add_suspect(user_id, username, info):
    """Listede yoksa ekler. Yeni eklendiyse True."""
    return _q("INSERT OR IGNORE INTO suspects(user_id, username, info, at) VALUES(?,?,?,?)", many=[(user_id, username, info, time.time())]) == 1


def clean_suspect(user_id, clean):
    _q("UPDATE suspects SET clean=? WHERE user_id=?", int(clean), user_id)


def bot_texts():
    """Reklam botu notu almış kişilerin yazdığı metinler (arşiv ve Cross ban kayıtları)."""
    who = "(SELECT username FROM notes WHERE note LIKE 'Reklam botu%')"
    return [r["content"] for r in _q(f"SELECT content FROM messages WHERE username COLLATE NOCASE IN {who}")] \
        + [m["content"] for r in _q(f"SELECT messages FROM cross WHERE lower(username) IN {who}") for m in json.loads(r["messages"])]


def oldest(user_id, channel):
    return _q("SELECT MIN(at) m FROM messages WHERE user_id=? AND channel=?", user_id, channel)[0]["m"]


def clean_suspects():
    """İnceleme'de temiz denmiş şüpheli hesapların kimlikleri."""
    return [r["user_id"] for r in _q("SELECT user_id FROM suspects WHERE clean=1")]


def bot_names():
    """Reklam botu olduğu bilinen adlar (küçük harf): notu öyle diyen ya da notu yokken Cross ban'de reklam botu sayılan."""
    known = notes()
    return {n for n, note in known.items() if note.startswith("Reklam botu")} | (
        {r["name"] for r in _q("SELECT DISTINCT lower(username) name FROM cross WHERE kind='bot'")} - set(known))
