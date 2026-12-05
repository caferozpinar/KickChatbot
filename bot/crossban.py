"""Cross ban sayfası: izlenen (moderatör olmadığın) kanallarda kalıcı ban yiyenler. Reklam botu kalıbına uyanlar ayrı
listelenir; diğerlerine (ör. yayıncıya hakaret) mesajlarına bakıp sen karar verirsin. Cross ban, cross ban'e katılan
moderasyon kanallarında banlar. Liste kicklog arşivinde (kicklog.db) durur: bütün kanallar için tek liste."""
import json, threading, time

from . import CFG, CURRENT, ROOT, archive, db, kick, kicklog, rules, slugs

MANUAL = "elle işaretlendi"  # panelden reklam botu sayılan kayıt: yeniden değerlendirme geri almaz
JOB = {"busy": False, "what": "", "done": 0, "total": 0, "added": 0, "error": None}  # geçmiş çekme ya da toplu ban


def _in(slug, fn):
    token = CURRENT.set(slug)
    try:
        return fn()
    finally:
        CURRENT.reset(token)


def watched():
    """İzleme modundaki kanallar: [(kanal, chatroom_id)]."""
    return [(c["slug"].lower(), c["chatroom_id"]) for c in ROOT["channels"] if c["chatroom_id"] and _in(c["slug"].lower(), lambda: CFG["watch"])]


def classify(rows):
    """Mesajlardan biri moderasyon kanallarından birinin reklam botu kalıbına uyuyorsa uyan kalıp, yoksa None."""
    def check():
        if CFG["watch"]:
            return None
        b = CFG["bots"]
        pats = rules.bot_patterns(b)
        return next((hit for r in rows if (hit := rules.bot_hit(r["content"], *pats, b["similarity_percent"]))), None)
    return next((hit for slug in slugs() if (hit := _in(slug, check))), None)


def add(channel, username, user_id, at, by, rows, status="open"):
    """Banı listeye ekler (aynı kanalda aynı kişi bir kez). rows: kişinin o kanaldaki mesajları. Eklendiyse True."""
    hit = classify(rows)
    msgs = sorted(({"content": r["content"], "at": r["at"], "deleted": bool(r.get("deleted"))} for r in rows if r["at"] <= at + 5),
                  key=lambda m: m["at"], reverse=True)[:10]
    return archive._q("INSERT OR IGNORE INTO cross VALUES(?,?,?,?,?,?,?,?,?,?,?)", many=[(
        f"{channel.lower()}:{username.lower()}", username, user_id, channel.lower(), at, by, "bot" if hit else "review", hit,
        json.dumps(msgs, ensure_ascii=False), status, "")]) == 1


def items():
    return [{**dict(r), "messages": json.loads(r["messages"])} for r in archive._q("SELECT * FROM cross ORDER BY at DESC")]


def _item(item_id):
    rows = archive._q("SELECT * FROM cross WHERE id=?", str(item_id))
    if not rows:
        raise ValueError("Kayıt bulunamadı")
    return dict(rows[0])


def _set(item_id, status, note=""):
    archive._q("UPDATE cross SET status=?, note=? WHERE id=?", status, note, item_id)


def _person(item_id):
    """Kaydın kişisinin aynı durumdaki (açık ya da kapalı) bütün kanal kayıtları: sayfada tek satır, işlemler hepsine."""
    it = _item(item_id)
    rows = [dict(r) for r in archive._q("SELECT * FROM cross WHERE lower(username)=? ORDER BY at DESC", it["username"].lower())]
    return [r for r in rows if (r["status"] == "open") == (it["status"] == "open")]


def everywhere(uid, name, why, bot=False, skip=None):
    """Cross ban'e katılan bütün moderasyon kanallarında banlar; her kanal kendi yazdırma moduna uyar, bir kanaldaki hata
    diğerlerini durdurmaz. Orada zaten banlıysa atlanır. skip: banın zaten atıldığı kanal."""
    out = {"done": [], "dry": [], "already": [], "failed": []}
    for c in [c for c in ROOT["channels"] if c["slug"].lower() != skip]:
        def one(slug=c["slug"]):
            if not CFG["cross_ban"] or CFG["watch"]:  # izlenen kanalda ban yetkisi yok
                return
            if db.status(uid) == "ban":
                return out["already"].append(slug)
            try:
                kick.ban(uid, f"Cross ban ({why})"[:100])
                db.log(uid, name, "panel", 0, "ban", f"cross ban{' (reklam botu)' if bot else ''}, kaynak: {why}", [])
                out["dry" if CFG["dry_run"] else "done"].append(slug)
            except Exception as e:
                out["failed"].append({"slug": slug, "error": str(e)[:200]})
        _in(c["slug"].lower(), one)
    if not any(out.values()):
        raise ValueError("Cross ban'e katılan moderasyon kanalı yok: Genel sayfasında aç")
    return out


def ban(item_id):
    group = _person(item_id)
    it = group[0]
    uid = next((r["user_id"] for r in group if r["user_id"]), None)
    if not uid:  # geçmişten gelen banda kicklog'da o kanalda mesajı yoksa: başka kanaldaki mesajından bulunur
        rows, _ = kicklog.search(it["username"], pages=1)
        if not rows:
            raise ValueError(f"{it['username']}: Kick numarası bulunamadı (kicklog'da hiç mesajı yok)")
        uid = rows[0]["user_id"]
        archive._q("UPDATE cross SET user_id=? WHERE lower(username)=?", uid, it["username"].lower())
    r = everywhere(uid, it["username"], f"{', '.join(sorted({g['channel'] for g in group}))} kanalında banlandı", any(g["kind"] == "bot" for g in group))
    for g in group:
        _set(g["id"], "banned", ", ".join(r["done"] + [s + " (yazdırma)" for s in r["dry"]]))
    return r


def act(body):
    action = body.get("action")
    if action == "ban":
        return ban(body["id"])
    if action in ("dismiss", "reopen"):
        for g in _person(body["id"]):
            _set(g["id"], "dismissed" if action == "dismiss" else "open")
        return {}
    if action == "markbot":  # kalıba uymasa da reklam botu: Reklam botları sekmesine geçer, banı "(reklam botu)" diye kaydedilir
        for g in _person(body["id"]):
            archive._q("UPDATE cross SET kind='bot', hit=? WHERE id=?", g["hit"] or MANUAL, g["id"])
        return {}
    if action == "reclassify":
        return reclassify()
    if action in ("pull", "banbots"):
        if JOB["busy"]:
            raise ValueError("Önceki iş sürüyor, bitince tekrar dene")
        if action == "pull" and not watched():
            raise ValueError("İzleme modunda kanal yok")
        JOB.update(busy=True, what=action, done=0, total=0, added=0, error=None)
        threading.Thread(target=_pull if action == "pull" else _ban_bots, daemon=True).start()
        return {}
    raise ValueError("Bilinmeyen işlem")


def reclassify():
    """Kalıplar değiştiyse açıktaki kayıtlar yeniden sınıflanır. Reklam botuna geçen kayıt sayısı."""
    moved = 0
    for i in items():
        if i["status"] == "open" and i["hit"] != MANUAL and (hit := classify(i["messages"])) != i["hit"]:
            archive._q("UPDATE cross SET kind=?, hit=? WHERE id=?", "bot" if hit else "review", hit, i["id"])
            moved += bool(hit) and i["kind"] != "bot"
    return {"moved": moved}


def _pull():
    """Kicklog'dan izlenen kanalların bütün kalıcı banları; listede olmayan her kişinin o kanaldaki mesajları çekilip sınıflanır."""
    try:
        reclassify()
        known, todo = {r["id"] for r in archive._q("SELECT id FROM cross")}, {}
        for slug, room in watched():
            for b in kicklog.channel_bans(room):
                key = f"{slug}:{b['username'].lower()}"
                if key not in known:
                    todo.setdefault(key, (slug, b))  # en yeni ban
            time.sleep(1)
        JOB["total"] = len(todo)
        for slug, b in todo.values():
            rows, _ = kicklog.search(b["username"], pages=1, channel=slug)
            rows = [{**r, "channel": r["channel"].lower(), "at": kicklog.epoch(r["at"])} for r in rows]
            archive.save_messages(rows)
            JOB["added"] += add(slug, b["username"], rows[0]["user_id"] if rows else None, b["at"], b["by"], rows)
            JOB["done"] += 1
            time.sleep(1)
    except (RuntimeError, OSError, ValueError, KeyError) as e:
        JOB["error"] = str(e)
    finally:
        JOB["busy"] = False


def _ban_bots():
    try:
        bots = {i["username"].lower(): i for i in items() if i["kind"] == "bot" and i["status"] == "open"}.values()  # kişi başına bir
        JOB["total"] = len(bots)
        for i in bots:
            try:
                ban(i["id"])
            except ValueError as e:  # numarası bulunamayan bot diğerlerini durdurmasın
                _set(i["id"], "open", str(e))
            JOB["done"] += 1
    except Exception as e:
        JOB["error"] = str(e)
    finally:
        JOB["busy"] = False
