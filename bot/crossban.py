"""Cross ban sayfası: izlenen (moderatör olmadığın) kanallarda kalıcı ban yiyenler. Reklam botu kalıbına uyanlar ayrı
listelenir; diğerlerine (ör. yayıncıya hakaret) mesajlarına bakıp sen karar verirsin. Cross ban, cross ban'e katılan
moderasyon kanallarında banlar. Liste kicklog arşivinde (kicklog.db) durur: bütün kanallar için tek liste."""
import contextvars, json, threading, time

from . import CFG, CURRENT, ROOT, archive, current, db, kick, kicklog, rules, slugs

MANUAL = "elle işaretlendi"  # panelden reklam botu sayılan kayıt: yeniden değerlendirme geri almaz
JOB = {"busy": False, "what": "", "done": 0, "total": 0, "added": 0, "found": 0, "error": None}  # geçmiş çekme, mesaj arama ya da toplu ban
SILENT = "Kicklog'da hiç mesajı yok"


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


def judge(msgs):
    """classify; mesajlar başka kanallardan geldiyse (channel alanı var) en az üçte biri reklam olmalı: sohbet eden birinin
    kalıba denk gelen tek mesajı onu toplu banlanan reklam botlarına düşürmesin."""
    hit = classify(msgs)
    if hit and any("channel" in m for m in msgs) and 3 * sum(bool(classify([m])) for m in msgs) < len(msgs):
        return None
    return hit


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


def _uids(rows):
    """Kullanıcı adı (küçük harf) -> Kick numarası; aynı kişinin bir kaydında varsa yeter."""
    return {r["username"].lower(): r["user_id"] for r in rows if r["user_id"]}


def fill_ids(rows):
    """Kick numarası olmayan kayıtlar (kicklog'da o kanalda mesajı yok) moderasyon kanallarının kendi chat kaydından
    tamamlanır ve kaydedilir; numara olmadan kişinin o kanaldaki banı görülmez."""
    missing = {r["username"].lower() for r in rows if not r["user_id"]} - set(_uids(rows))
    for slug in slugs():
        if not missing:
            break
        for name, uid in _in(slug, lambda: db.user_ids(missing)).items():
            archive._q("UPDATE cross SET user_id=? WHERE lower(username)=? AND user_id IS NULL", uid, name)
            missing.discard(name)
            for r in rows:
                if r["username"].lower() == name:
                    r["user_id"] = uid


def banned_here(rows):
    """Seçili kanalda banlı olanların adları (küçük harf); seçili kanal izleme modundaysa None (sayfa her şeyi gösterir).
    Kaynak kanalın kendi kaydı: botun/panelin attığı, canlıyken görülen ve kicklog'dan eşitlenen banlar."""
    if CFG["watch"]:
        return None
    return {name for name, uid in _uids(rows).items() if db.status(uid) == "ban"}


def _ours():
    """Moderasyon kanallarının yerel kaydı: ({kullanıcı numarası: banlı olduğu kanallar}, banını açtıklarımız)."""
    banned, freed = {}, set()
    for c in ROOT["channels"]:
        b, f = _in(c["slug"].lower(), lambda: (set(), set()) if CFG["watch"] else db.ban_state())
        for uid in b:
            banned.setdefault(uid, []).append(c["slug"])
        freed |= f
    return banned, freed


def view():
    """Cross ban sayfası seçili kanala göre: o kanalda banlı olmayan kapanmış (banlandı) kayıtlar yeniden açık görünür
    (banını biz açtıysak kapalı kalır), o kanalda banlı olan açık kayıtlar kapanmış görünür. Yalnızca gösterim; kayıtların
    kendisi değişmez. banned_in, freed, known_bot: Kapananlar'ın alt sekmeleri için, hepsi yerel kayıttan."""
    rows = items()
    fill_ids(rows)
    here, uids, bots = banned_here(rows), _uids(rows), archive.bot_names()
    banned, freed = _ours()
    silent = {r["username"].lower() for r in rows} - {r["username"].lower() for r in rows if r["messages"]}
    last = archive.last_messages(silent)  # ban kaydında mesajı yok ama arşivde başka kanaldan mesajı olabilir
    for r in rows:
        if m := last.get(r["username"].lower()):
            r["messages"] = [m]
    def extra(name):
        uid = uids.get(name)
        return {"here": None if here is None else name in here, "banned_in": banned.get(uid, []), "freed": uid in freed, "known_bot": name in bots}
    return {"items": [{**r, **extra(r["username"].lower())} for r in archive.with_notes(rows)],
            "channel": None if here is None else current()}


def local_messages(body):
    """Kişinin bilgisayarda kayıtlı bütün mesajları, en yeni başta: arşiv, kanal kayıtları ve Cross ban kaydı. Webden bir şey çekilmez."""
    name = _item(body["id"])["username"]
    rows = [r for r in items() if r["username"].lower() == name.lower()]
    uid = _uids(rows).get(name.lower())
    out = {m["id"]: {k: m[k] for k in ("channel", "content", "at", "deleted")} for m in archive.messages(name, uid)}
    for slug in slugs():
        for m in _in(slug, lambda: db.history(uid or (db.find_user(name) or {}).get("user_id"))["messages"]):
            out.setdefault(m["id"], {"channel": slug, "content": m["content"], "at": m["at"], "deleted": m["deleted"]})
    seen = {(m["channel"], m["content"]) for m in out.values()}
    extra = [{"channel": r["channel"], **m} for r in rows for m in r["messages"] if (m.get("channel", r["channel"]), m["content"]) not in seen]
    return {"messages": sorted([*out.values(), *extra], key=lambda m: m["at"], reverse=True)[:200]}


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


def _group(body):
    """Sayfadaki satırın kayıtları: ids verilirse hepsi (kanala göre görünümde açık ve kapalı kayıt aynı satırda olabilir)."""
    out = {}
    for i in body.get("ids") or [body["id"]]:
        out.update({r["id"]: r for r in _person(i)})
    return sorted(out.values(), key=lambda r: r["at"], reverse=True)


def _uid(group):
    """Kişinin Kick numarası; geçmişten gelen banda kicklog'da o kanalda mesajı yoksa başka kanaldaki mesajından bulunur."""
    it = group[0]
    uid = next((r["user_id"] for r in group if r["user_id"]), None)
    if not uid:
        rows, _ = kicklog.search(it["username"], pages=1)
        if not rows:
            raise ValueError(f"{it['username']}: Kick numarası bulunamadı (kicklog'da hiç mesajı yok)")
        uid = rows[0]["user_id"]
        archive._q("UPDATE cross SET user_id=? WHERE lower(username)=?", uid, it["username"].lower())
    return uid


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


def ban(body):
    group = _group(body)
    it = group[0]
    r = everywhere(_uid(group), it["username"], f"{', '.join(sorted({g['channel'] for g in group}))} kanalında banlandı", any(g["kind"] == "bot" for g in group))
    for g in group:
        _set(g["id"], "banned", ", ".join(r["done"] + [s + " (yazdırma)" for s in r["dry"]]))
    return r


def ban_here(body):
    """Yalnızca seçili kanalda ban (cross ban'e katılmasa da). Diğer kanalların görünümünde kişi açık kalır."""
    if CFG["watch"]:
        raise ValueError("Seçili kanal izleme modunda: orada ban yetkin yok")
    group = _group(body)
    it, uid = group[0], _uid(group)
    why = f"{', '.join(sorted({g['channel'] for g in group}))} kanalında banlandı"
    kick.ban(uid, f"Cross ban sayfası ({why})"[:100])
    db.log(uid, it["username"], "panel", 0, "ban", f"cross ban sayfasından, kaynak: {why}", [])
    for g in group:
        _set(g["id"], "banned", current() + (" (yazdırma)" if CFG["dry_run"] else ""))
    return {"dry": CFG["dry_run"]}


def _background(fn, *args):
    # Kicklog boş cevabı seçili kanalla doğrular: iş parçacığı kanal bağlamını devralmazsa hata verir
    threading.Thread(target=contextvars.copy_context().run, args=(fn, *args), daemon=True).start()


def act(body):
    action = body.get("action")
    if action == "ban":
        return ban(body)
    if action == "banhere":
        return ban_here(body)
    if action in ("dismiss", "reopen"):
        for g in _group(body):
            _set(g["id"], "dismissed" if action == "dismiss" else "open")
        return {}
    if action == "markbot":  # kalıba uymasa da reklam botu: Reklam botları sekmesine geçer, banı "(reklam botu)" diye kaydedilir
        for g in _group(body):
            archive._q("UPDATE cross SET kind='bot', hit=? WHERE id=?", g["hit"] or MANUAL, g["id"])
        return {}
    if action == "reclassify":
        return reclassify()
    if action == "messages":
        return local_messages(body)
    if action in ("pull", "banbots", "lookup"):
        if JOB["busy"]:
            raise ValueError("Önceki iş sürüyor, bitince tekrar dene")
        if action == "pull" and not watched():
            raise ValueError("İzleme modunda kanal yok")
        if action == "lookup" and not _silent():
            raise ValueError("İncelenecek'te mesajı olmayan kayıt yok")
        JOB.update(busy=True, what=action, done=0, total=0, added=0, found=0, error=None)
        if action in ("pull", "lookup"):
            _background(_fetch, action)
        else:  # seçili kanalın Reklam botları sekmesindekiler: açık olanlar ve o kanalda banlı olmayan banlanmışlar
            rows = items()
            here, uids, freed = banned_here(rows), _uids(rows), _ours()[1]  # freed: banını açtığımız kişi toplu banla geri banlanmasın
            todo = {i["username"].lower(): i for i in rows if i["kind"] == "bot" and (i["status"] == "open" if here is None
                    else (i["status"] == "open" or i["status"] == "banned" and uids.get(i["username"].lower()) not in freed) and i["username"].lower() not in here)}
            _background(_ban_bots, list(todo.values()))
        return {}
    raise ValueError("Bilinmeyen işlem")


def reclassify():
    """Kalıplar değiştiyse açıktaki kayıtlar yeniden sınıflanır. Reklam botuna geçen kayıt sayısı."""
    moved = 0
    for i in items():
        if i["status"] == "open" and i["hit"] != MANUAL and (hit := judge(i["messages"])) != i["hit"]:
            archive._q("UPDATE cross SET kind=?, hit=? WHERE id=?", "bot" if hit else "review", hit, i["id"])
            moved += bool(hit) and i["kind"] != "bot"
    return {"moved": moved}


def _fetch(action):
    """Kicklog işleri. pull: geçmiş banlar, ardından mesajsız kalanların diğer kanallardaki mesajları; lookup: yalnızca ikincisi."""
    try:
        if action == "pull":
            _pull()
        _lookup([i for i in _silent() if action == "lookup" or i["note"] != SILENT])  # boş çıkana her çekimde yeniden bakılmaz
        _sync_ours()
    except (RuntimeError, OSError, ValueError, KeyError) as e:
        JOB["error"] = str(e)
    finally:
        JOB.update(busy=False, what=action)


def _pull():
    """Kicklog'dan izlenen kanalların bütün kalıcı banları; listede olmayan her kişinin o kanaldaki mesajları çekilip sınıflanır."""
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
        rows = _search(b["username"], channel=slug)
        JOB["added"] += add(slug, b["username"], rows[0]["user_id"] if rows else None, b["at"], b["by"], rows)
        JOB["done"] += 1
        time.sleep(1)


def _search(name, uid=None, channel=None):
    """Kişinin kicklog'daki son mesajları (en çok 50), arşive de yazılır."""
    rows, _ = kicklog.search(name, uid, pages=1, channel=channel)
    rows = [{**r, "channel": r["channel"].lower(), "at": kicklog.epoch(r["at"])} for r in rows]
    archive.save_messages(rows)
    return rows


def _silent():
    """İncelenecek'te olup hiçbir kaydında mesajı olmayanlar, kişi başına en yeni kayıt."""
    rows, out = items(), {}
    spoke = {r["username"].lower() for r in rows if r["messages"]}
    for r in rows:
        if r["status"] == "open" and r["kind"] == "review" and r["username"].lower() not in spoke:
            out.setdefault(r["username"].lower(), r)
    return list(out.values())


def _lookup(todo):
    """Banlandığı kanalda mesajı olmayanların bütün kanallardaki son 10 mesajı kayda yazılır, reklam botuysa Reklam botları'na geçer. Kimse banlanmaz."""
    JOB.update(what="lookup", done=0, total=len(todo))
    for i in todo:
        rows = _search(i["username"], i["user_id"])
        if rows:
            msgs = [{k: r[k] for k in ("channel", "content", "at", "deleted")} for r in rows[:10]]
            hit = judge(msgs)
            archive._q("UPDATE cross SET messages=?, kind=?, hit=?, note='' WHERE id=? AND status='open' AND kind='review'",
                       json.dumps(msgs, ensure_ascii=False), "bot" if hit else "review", hit, i["id"])
            archive._q("UPDATE cross SET user_id=? WHERE lower(username)=? AND user_id IS NULL", rows[0]["user_id"], i["username"].lower())
            JOB["found"] += 1
        else:
            archive._q("UPDATE cross SET note=? WHERE id=? AND status='open'", SILENT, i["id"])
        JOB["done"] += 1
        time.sleep(1)


def _sync_ours():
    """Moderasyon kanallarının kicklog'daki kalıcı banları, listedeki kişiler için o kanalın kaydına yazılır: başka
    moderatörün elle attığı ya da bot kapalıyken atılan banlar da bilinsin, açılanlar açılmış sayılsın."""
    rows = items()
    fill_ids(rows)
    uids = _uids(rows)
    ours = [(c["slug"].lower(), c["chatroom_id"]) for c in ROOT["channels"] if c["chatroom_id"] and not _in(c["slug"].lower(), lambda: CFG["watch"])]
    JOB.update(what="sync", done=0, total=len(ours))
    for slug, room in ours:
        bans = [b for b in kicklog.channel_bans(room) if b["username"].lower() in uids]
        def apply():
            for b in sorted(bans, key=lambda b: b["at"]):  # eskiden yeniye: son durum en yeni bandan
                uid = uids[b["username"].lower()]
                if not b["removed"]:
                    if b["at"] > db.last_action(uid, "unban"):  # panelden sonradan açılmadıysa
                        db.set_status(uid, "ban")
                elif db.status(uid) == "ban" and (b["ended"] or b["at"]) > db.last_action(uid, "ban"):
                    db.clear_status(uid)  # kicklog'a göre ban açılmış, bizim kaydımızda ondan sonra ban yok
        _in(slug, apply)
        JOB["done"] += 1
        time.sleep(1)


def _ban_bots(bots):
    try:
        JOB["total"] = len(bots)
        for i in bots:
            try:
                ban({"id": i["id"]})
            except ValueError as e:  # numarası bulunamayan bot diğerlerini durdurmasın
                _set(i["id"], i["status"], str(e))
            JOB["done"] += 1
    except Exception as e:
        JOB["error"] = str(e)
    finally:
        JOB["busy"] = False
