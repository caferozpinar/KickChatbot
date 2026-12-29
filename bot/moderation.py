"""Her chat mesajına kuralları uygular: yasaklı kelime, caps, etiket."""
import collections, contextvars, datetime, itertools, json, queue, re, threading, time

from . import CFG, CURRENT, STATE, archive, channel, crossban, current, db, kick, kicklog, llm, rules, slugs


def blacklist(targeted=False):
    """targeted=False: her zaman yasak kelimeler. True: yalnızca birine yöneltilmişse yasak olanlar."""
    return [w for w in CFG["blacklist"]["words"] if w["targeted"] == targeted]


NOTES = collections.deque(maxlen=50)  # panelin masaüstü bildirimi olarak gösterdiği olaylar
_note_id = itertools.count(1)


def notify(kind, uid, name, text):
    NOTES.append({"id": next(_note_id), "channel": current(), "kind": kind, "user_id": uid, "username": name, "text": text[:200]})


_last = {}  # (kanal, komut) -> son cevaplanma zamanı


def command(text, name):
    """Mesaj bir komutla başlıyorsa (ör. !abone nasıl olunur) yazanı etiketleyerek cevabını chate yazar."""
    c, words = CFG["commands"], text.lower().split()
    if not c["enabled"]:
        return False
    for item in c["items"]:
        trigger = item["trigger"].lower()
        if words[:1] == [trigger]:
            key = (current(), trigger)
            if time.time() - _last.get(key, 0) >= c["cooldown_seconds"]:  # aynı komuta art arda yazılınca chat dolmasın
                _last[key] = time.time()
                print(f"[komut] {name}: {trigger}", flush=True)
                kick.send(f"@{name} {item['response']}")
            return True
    return False


def _spawn(fn, *args):
    """Ayrı iş parçacığında çalıştırır; yeni iş parçacığı kanal bağlamını kendiliğinden almaz, kopyası verilir."""
    threading.Thread(target=contextvars.copy_context().run, args=(fn, *args), daemon=True).start()


def identity(idt):
    """Chat penceresinde Kick'teki gibi gösterilecek kısım: renk, rozetler, seçili global rozet resimleri."""
    if not idt:
        return None
    return json.dumps({"color": idt.get("color") or "",
                       "badges": [{"type": b.get("type"), "count": b.get("count")} for b in idt.get("badges") or []],
                       "images": [{"name": b.get("name"), "src": b["image_url"]} for b in sorted(idt.get("badges_v2") or [], key=lambda b: b.get("sort_order", 0))
                                  if b.get("selected") and str(b.get("image_url", "")).startswith("https://")]}, ensure_ascii=False)


def from_websocket(m, broadcaster_id):
    """Websocket mesajını handle()'ın beklediği biçime çevirir."""
    s = m["sender"]
    return {"message_id": m["id"], "content": m["content"], "broadcaster": {"user_id": broadcaster_id},
            "sender": {"user_id": s["id"], "username": s["username"], "identity": s.get("identity")},
            "reply_to": reply_to(m)}


def reply_to(m):
    """Cevap mesajıysa cevaplanan mesajın {id, user_id, username, content}'i, değilse None."""
    meta = m.get("metadata") or {}
    msg, who = meta.get("original_message") or {}, meta.get("original_sender") or {}
    return {"id": str(msg["id"]), "user_id": who.get("id"), "username": who.get("username", ""), "content": msg.get("content") or ""} if msg.get("id") else None


def helper(ev):
    """Geçici moderatör bir mesaja komutla cevap verdiyse işlemi uygular ve kime/kim istedi diye kaydeder. İşlendiyse True."""
    reply, name = ev.get("reply_to"), ev["sender"]["username"]
    h = CFG["helpers"]
    words = ev["content"].lower().split()
    if not h["enabled"] or not reply or name.lower() not in [n.lower() for n in h["nicks"]] or not words:
        return False
    cmd = next((c for c in h["commands"] if c["trigger"].lower() == words[0]), None)
    if not cmd:
        return False
    row = db.message(reply["id"])
    # Korunanlar: yayıncı, muaf rozetliler ve geçici moderatörlerin kendisi.
    if reply["user_id"] == ev["broadcaster"]["user_id"] or (row and row["exempt"]) or reply["username"].lower() in [n.lower() for n in h["nicks"]]:
        print(f"[yardımcı] {name}: {cmd['trigger']} reddedildi, {reply['username']} korumalı", flush=True)
        return True
    do, minutes = cmd["do"], cmd["minutes"] or 5
    print(f"[yardımcı] {name} istedi: {cmd['trigger']} -> {reply['username']} ({do})", flush=True)
    evidence = [row] if row else [{"id": reply["id"], "user_id": reply["user_id"], "username": reply["username"], "content": ""}]
    db.log(reply["user_id"], reply["username"], "yardimci", 0, do, f"{name} istedi: {cmd['trigger']}", evidence)
    kick.delete(reply["id"])
    if do == "timeout":
        kick.timeout(reply["user_id"], minutes, f"{name} istedi")
    elif do == "ban":
        kick.ban(reply["user_id"], f"{name} istedi")
    return True


def scan_history(me):  # kicklog'a ulaşılamadıysa False
    """Kanalda ilk kez yazanın ya da yeni takipçinin başka kanallardaki mesajlarına (kicklog) bakar; reklam botu kalıbı varsa banlar,
    bulunan mesajlar kanıt olur. me: {id, user_id, username, content}; takipçide id ve user_id None (kimlik kicklog'dan alınır)."""
    name, b = me["username"], CFG["bots"]
    try:
        rows = kicklog.history(name, me["user_id"])
    except Exception as e:  # kicklog'a ulaşılamadı: kişi normal kurallarla denetlenmeye devam eder
        print(f"[geçmiş tarama] {name}: kicklog hatası: {e}", flush=True)
        return False
    pats = rules.bot_patterns(b)
    hits = [(r, f) for r in rows if (f := rules.bot_hit(r["content"], *pats, b["similarity_percent"]))]
    if not hits:
        print(f"[geçmiş tarama] {name}: {len(rows)} mesaj, reklam yok", flush=True)
        return
    if not STATE["running"] or not b["enabled"]:  # tarama sürerken kanal durdurulduysa
        return
    uid, found = me["user_id"] or hits[0][0]["user_id"], hits[0][1]
    evidence = ([me] if me["id"] else []) + [{**r, "content": f"[{r['channel']}] {r['content']}"} for r, _ in hits[:10]]
    db.log(uid, hits[0][0]["username"], "bot", 0, "ban", f"{found} (başka kanallardaki {len(hits)} mesajında" + ("" if me["id"] else ", yeni takipçi") + ")", evidence)
    print(f"[geçmiş tarama] {name}: başka kanallarda {len(hits)} reklam mesajı ('{found}'), ban", flush=True)
    if me["id"]:
        kick.delete(me["id"])
    kick.ban(uid, "Reklam botu (başka kanallardaki mesajları)")
    _auto_cross(uid, hits[0][0]["username"], found)


_cards, _logs = threading.Lock(), threading.Lock()  # akında Kick'e ve kicklog'a tek tek sorulur; kicklog beklerken silmeler gecikmesin diye ayrı


def _suspicious(name):
    """Kick kartına göre seviyesi eşikte ya da altındaysa (kimlik, ad, bilgi), üstündeyse False, kart alınamadıysa None."""
    try:
        with _cards:
            u = kick.user_card(name)
    except Exception as e:
        return print(f"[şüpheli hesap] {name}: Kick kartı alınamadı: {e}", flush=True)
    if u["level"] is None or u["level"] > CFG["bots"]["follow_max_level"]:
        return False
    return u["id"], u["username"], f"seviye {u['level']}, hesap {datetime.date.fromtimestamp(u['created']):%d.%m.%Y} ({int((time.time() - u['created']) // 86400)} gün)"


def watch_follower(name):
    """Yeni takipçi düşük seviyeliyse şüpheli listesine girer: ceza yok, kanallardan birine ilk mesajını yazınca bakılır."""
    s = not db.find_user(name) and _suspicious(name)  # bu kanalda daha önce yazmışsa tanıdık
    if s and archive.add_suspect(*s):
        info, clean = s[2], False
        try:  # takip ile ilk mesaj arasında kicklog'a bakmaya vakit var: başka kanallarda reklamsız mesajı ve banı yoksa ilk mesajı silinmez
            with _logs:
                rows = kicklog.history(s[1], s[0])
            hits, bans = _bot_hits(rows), kicklog.stats(s[1])["permanent"]
            clean = bool(rows) and not hits and not bans
            info += f", başka kanallarda {len(rows)}{'+' if len(rows) >= 100 else ''} mesaj, {bans} ban kaydı"
        except Exception as e:
            print(f"[şüpheli hesap] {name}: {e}", flush=True)
        if clean:
            archive.clean_suspect(s[0], True)
        db.log(s[0], s[1], "takip", 0, "izleme", info + (", temiz" if clean else ""), [])
        print(f"[şüpheli hesap] {name}: {info}, {'temiz' if clean else 'takibe alındı'}", flush=True)


def _bot_hits(rs):
    """Reklam olan mesajlar: (mesaj, neden) listesi. Kalıp ya da bilinen botların hazır mesajı."""
    b = CFG["bots"]
    pats, texts = rules.bot_patterns(b), {t for t in map(rules.canned, archive.bot_texts()) if t}
    check = lambda t: rules.bot_hit(t, *pats, b["similarity_percent"]) or (rules.canned(t) in texts and "bilinen botların hazır mesajı")
    return [(r, f) for r in rs if (f := check(r["content"]))]


def first_message(me, known):
    """Şüphelinin kanaldaki ilk mesajı: önce silinir, sonra bakılır. Reklamsa (kalıp ya da bilinen botların hazır mesajı; bu mesajda
    ya da başka kanallarda) ban, değilse İnceleme. known False ise seviyesi önce Kick'e sorulur (listedeyse yeniden: yükseldiyse silinmez)."""
    uid, name, b = me["user_id"], me["username"], CFG["bots"]
    listed = archive.suspect(uid)
    if not known:
        s = _suspicious(name)
        if s is False and listed:  # takip ettiğinden beri seviyesi eşiği geçti: artık şüpheli değil
            archive.clean_suspect(uid, True)
            print(f"[şüpheli hesap] {name}: seviyesi yükselmiş, ilk mesajı silinmedi", flush=True)
            return
        if not s and not listed:
            return
        if s:
            archive.add_suspect(uid, name, s[2])
    what = "silindi"
    try:
        kick.delete(me["id"])
    except Exception as e:  # silinemese de incelensin
        what = "silinemedi"
        print(f"[şüpheli hesap] {name}: mesaj silinemedi: {e}", flush=True)
    info, rows = archive.suspect(uid)["info"], []
    found_in = _bot_hits
    hits = found_in([me])
    if not hits:  # mesajın kendisi reklamsa kicklog beklenmez
        try:
            with _logs:
                rows = kicklog.history(name, uid)
            info += f", başka kanallarda {len(rows)}{'+' if len(rows) >= 100 else ''} mesaj"
            hits = found_in(rows)
        except Exception as e:
            info += ", mesaj geçmişine bakılamadı"
            print(f"[şüpheli hesap] {name}: {e}", flush=True)
    show = lambda rs: [me] + [{**r, "content": f"[{r['channel']}] {r['content']}"} for r in rs if r is not me][:10]
    if hits:
        found = hits[0][1]
        db.log(uid, name, "bot", 0, "ban", f"{found} (şüpheli hesap, {info})", show([r for r, _ in hits]))
        print(f"[şüpheli hesap] {name}: {me['content']!r} -> '{found}', ban", flush=True)
        kick.ban(uid, "Reklam botu")
        return _auto_cross(uid, name, found)
    try:
        info += f", {kicklog.stats(name)['permanent']} ban kaydı"
    except Exception as e:
        print(f"[şüpheli hesap] {name}: {e}", flush=True)
    db.log(uid, name, "takip", 0, "delete", f"ilk mesajı {what}: {info}", show(rows), "open")
    print(f"[şüpheli hesap] {name}: {me['content']!r} {what}, incelemeye ({info})", flush=True)


def _needs_check(ev):
    """İlk mesajı şüpheli mi: True (silinecek), None (seviyesi Kick'ten sorulacak) ya da False.
    Listedeki hesaba bütün moderasyon kanallarında, listede olmayana yalnızca ayarı açık kanalda bakılır."""
    uid, idt, b = ev["sender"]["user_id"], ev["sender"].get("identity") or {}, CFG["bots"]
    if not b["enabled"] or not db.is_first(uid, ev["message_id"]):
        return False
    if s := archive.suspect(uid):  # takipte düşük seviyeliydi; seviyesi o zamandan beri yükselmiş olabilir, yeniden sorulur
        return False if s["clean"] else None
    if not b["follow_check"] or idt.get("badges"):  # abone gibi rozeti olan bot değildir
        return False
    level = next((x.get("metadata", {}).get("level") for x in idt.get("badges_v2") or [] if x.get("name") == "level"), None)
    return None if level is None or level <= b["follow_max_level"] else False


def _auto_cross(uid, name, found):
    """Reklam botu banından sonra, açıksa cross ban'e katılan diğer kanallarda da banlar (arka planda)."""
    if CFG["bots"]["auto_cross"] and CFG["cross_ban"]:
        def run():
            try:
                r = crossban.everywhere(uid, name, f"{current()} kanalında reklam botu: {found}", bot=True, skip=current())
                print(f"[otomatik cross ban] {name}: " + (", ".join(r["done"] + [s + " (yazdırma)" for s in r["dry"]]) or "yeni kanal yok"), flush=True)
            except Exception as e:
                print(f"[otomatik cross ban] {name}: {e}", flush=True)
        _spawn(run)


_scans = queue.Queue()  # tek sırayla: akın gelince kicklog'a aynı anda onlarca istek gitmesin


def queue_scan(me):
    """Taramayı sıraya koyar. Arşive de yazılır: kicklog bozukken uygulama kapanırsa bekleyenler kaybolmasın."""
    archive._q("INSERT OR REPLACE INTO scans VALUES(?,?,?)", current(), me["username"].lower(), json.dumps(me, ensure_ascii=False))
    _scans.put((contextvars.copy_context(), me))


def resume_scans():
    """Açılışta: önceki çalışmadan kalan taramalar yeniden sıraya girer."""
    for r in archive._q("SELECT * FROM scans ORDER BY rowid"):
        ctx = contextvars.copy_context()
        ctx.run(CURRENT.set, r["channel"])
        _scans.put((ctx, json.loads(r["me"])))


def _scan(me):
    """Kicklog'un araması bozuksa düzelene kadar bekler (sıradakiler de bekler); çalışır görünüp hata verirse 3 kez dener."""
    for _ in range(3):
        while kicklog.down():
            time.sleep(60)
        if current() not in slugs() or scan_history(me) is not False:  # kanal beklerken listeden kaldırılmış olabilir
            break
        time.sleep(60)


def _scanner():
    while True:
        ctx, me = _scans.get()
        try:
            ctx.run(_scan, me)
        except Exception as e:
            print(f"[geçmiş tarama] hata: {e}", flush=True)
        archive._q("DELETE FROM scans WHERE channel=? AND name=?", ctx[CURRENT], me["username"].lower())


threading.Thread(target=_scanner, name="gecmis-tarama", daemon=True).start()


SPAM_GAP = 10  # benzer iki mesajın arasında kişinin kendi yazabileceği en çok mesaj
_net_banned = set()  # (kanal, kullanıcı): ağdan ban atıldı (deneme modunda durum tablosu yazılmadığı için tekrar atılmasın)


def _each_target(fn):
    """Reklam botu ağına katılan her moderasyon kanalında (bağlamdaki kanal hariç) fn() çalışır; dönen değerlerin listesi."""
    src, out = current(), []
    for slug in slugs():
        if slug == src:
            continue
        def run(slug=slug):
            CURRENT.set(slug)
            b = CFG["bots"]
            if not CFG["watch"] and STATE["running"] and b["enabled"] and b["network"]:
                out.append(fn())
        contextvars.copy_context().run(run)
    return out


def network(rows, why):
    """İzlenen kanaldaki mesajları ağdaki moderasyon kanallarının reklam kalıplarıyla dener; uyduğu kanalda önceden ban atar.
    Bir kanalda bile uyduysa True. rows: aynı kişinin mesajları (id, user_id, username, content)."""
    if not rows:
        return False
    src, uid, name = current(), rows[0]["user_id"], rows[-1]["username"]

    def check():
        b = CFG["bots"]
        hits = [(r, f) for r in rows if (f := rules.bot_hit(r["content"], *rules.bot_patterns(b), b["similarity_percent"]))]
        if not hits:
            return False
        if db.status(uid) == "ban" or (current(), uid) in _net_banned:
            return True
        _net_banned.add((current(), uid))
        db.log(uid, name, "bot", 0, "ban", f"{hits[0][1]} ({src} kanalında yakalandı{', ' + why if why else ''})",
               [{**r, "content": f"[{src}] {r['content']}"} for r, _ in hits])
        print(f"[reklam ağı] {name}: {src} kanalında reklam ('{hits[0][1]}') -> {current()} kanalında ban", flush=True)
        _spawn(kick.ban, uid, f"Reklam botu ({src} kanalında yakalandı)")
        return True
    return any(_each_target(check))


def mod_event(ev):
    """Başka bir moderatörün (ya da senin Kick arayüzünden) yaptığı silme/timeout/ban olayı.
    Silinen mesaj yasaklı kelime sayacına eklenir; sayaç dolunca bot timeout/ban atar. Timeout ve ban yalnızca kaydedilir."""
    if ev["_event"] == "deleted":  # chat penceresi silineni üstü çizili gösterir; kanal durdurulmuş olsa da
        db.mark_deleted(str((ev.get("message") or {}).get("id") or ""))
    if not STATE["running"]:  # durdurulmuş kanalda sayaç ve ceza işlemez
        return
    if ev["_event"] == "reward":
        return reward(ev)
    print(f"[mod olayı] {current()} {ev}", flush=True)  # shortcut: olay alanları resmî belgeye değil gözleme dayanıyor; Kick değiştirirse buradan anlaşılır
    if ev["_event"] == "deleted":
        mid = str((ev.get("message") or {}).get("id") or "")
        if not mid or (current(), "msg", mid) in kick.MINE:
            return
        row = db.message(mid)
        if row is None or row["exempt"]:  # tanımadığımız mesaj ya da muaf kişi
            return
        uid, name = row["user_id"], row["username"]
        if CFG["watch"]:  # izlenen kanal: yalnızca kayıt; silinen mesaj reklamsa ağdaki kanallarda ban
            db.log(uid, name, "mod", 0, "delete", "mesajı kanalın moderatörü sildi", [row])
            network([dict(row)], "mesajı silindi")
            return
        bl = CFG["blacklist"]
        if not (bl["enabled"] and bl["mod_strikes"]):  # aynı kanalda başka bot da çalışıyorsa onun silmesi iki kez sayılmasın
            db.log(uid, name, "mod", 0, "delete", "mesajı başka bir moderatör sildi (sayaca eklenmedi)", [row])
            return
        count = db.bump(uid, "blacklist")
        action = rules.blacklist_action(count, CFG["blacklist"]["strikes_before_timeout"])
        db.log(uid, name, "mod", count, action, "mesajı başka bir moderatör sildi", [row])
        print(f"[mod silmesi] {name}: ihlal #{count}, karar: {action}", flush=True)
        if action == "timeout":
            kick.timeout(uid, CFG["blacklist"]["timeout_minutes"], "Moderatör silmeleri")
        elif action == "ban":
            kick.ban(uid, "Moderatör silmeleri")
    elif ev["_event"] == "banned":
        who, by = ev.get("user") or {}, (ev.get("banned_by") or {}).get("username", "?")
        if who.get("id") is None or (current(), "user", who["id"]) in kick.MINE:
            kick.MINE.discard((current(), "user", who.get("id")))
            return
        action = "ban" if ev.get("permanent") else "timeout"
        try:
            until = None if ev.get("permanent") else datetime.datetime.fromisoformat(ev["expires_at"]).timestamp()
        except (KeyError, TypeError, ValueError):
            until = time.time() + int(ev.get("duration") or 0) * 60
        db.set_status(who["id"], action, until)
        db.log(who["id"], who.get("username", "?"), "mod", 0, action, f"{by} attı" + ("" if ev.get("permanent") else f" (bitiş: {ev.get('expires_at')})"), [])
        if CFG["watch"] and ev.get("permanent"):  # izlenen kanalda ban: reklamsa ağda ban; her durumda Cross ban sayfasına düşer
            rows = [dict(r) for r in db.recent(10, who["id"])]
            banned = network(rows, f"{by} banladı")
            crossban.add(current(), who.get("username", "?"), who["id"], time.time(), by, rows, "banned" if banned else "open")


def reward(ev):
    """Sadakat puanı ödülü kullanıldı: ayarda bu adla bir ödül varsa kullanana ya da ödüle yazdığı kişiye timeout atar, mesajını yazar.
    Mesajda {kullanıcı} ödülü kullanan, {hedef} işlemin yapıldığı kişi, {yazı} ödüle yazılan metin olur.
    Listede olmayan ödül atlanır. Yayıncıya ve (ödülde koruma açıksa) muaf rozetlilere timeout atılmaz; o zaman mesaj da yazılmaz."""
    title, name, text = ev.get("reward_title") or "", ev.get("username") or "?", (ev.get("user_input") or "").strip()
    item = next((i for i in CFG["rewards"]["items"] if i["title"].lower() == title.strip().lower()), None)
    if not CFG["rewards"]["enabled"] or not item:
        return
    print(f"[ödül] {name}: {title!r} {text!r}", flush=True)
    if item["target"] == "self":
        who = {"user_id": ev.get("user_id"), "username": name}
    else:  # ödüle yazılan ilk kelime kişinin adı ('@ali', 'ali uçsun')
        m = re.match(r"@?([\w-]{1,50})", text)
        who = m and db.known_user(m[1])
        if m and not who:  # bu kanalda hiç yazmamış: Kick'e sorulur
            try:
                card = kick.user_card(m[1])
                who = {"user_id": card["id"], "username": card["username"]}
            except Exception:
                pass
        if not who:
            print(f"[ödül] {title}: {text!r} adlı kişi bulunamadı, işlem yapılmadı", flush=True)
            db.log(ev.get("user_id"), name, "odul", 0, "inceleme", f"{title}: \"{text}\" adlı kişi bulunamadı", [], "open")
            return
    if item["minutes"]:
        last = db.recent(1, who["user_id"])
        if who["user_id"] == (channel() or {}).get("broadcaster_user_id") or (item["protect"] and ((last and last[0]["exempt"]) or who["username"].lower() in (n.lower() for n in CFG["exempt_names"]))):
            print(f"[ödül] {title}: {who['username']} korumalı, işlem yapılmadı", flush=True)
            return
        db.log(who["user_id"], who["username"], "odul", 0, "timeout", f"{name}: {title}" + (f" ({text})" if text else ""), [])
        kick.timeout(who["user_id"], item["minutes"], f"Ödül: {title}")
    if item["message"]:
        kick.send(item["message"].replace("{kullanıcı}", name).replace("{hedef}", who["username"]).replace("{yazı}", text))


def store(ev):
    """Mesajı kaydeder (chat penceresinde hemen görünsün). False dönerse mesaj daha önce gelmiştir."""
    s, r = ev["sender"], ev.get("reply_to")
    return db.add_message(ev["message_id"], s["user_id"], s["username"], ev["content"],
                          rules.is_exempt(ev, CFG["exempt_badges"], CFG["exempt_names"]), identity(s.get("identity")),
                          r and json.dumps({k: r.get(k) or "" for k in ("id", "username", "content")}, ensure_ascii=False))


def handle(ev, stored=False):
    sender, text, mid = ev["sender"], ev["content"], ev["message_id"]
    uid, name = sender["user_id"], sender["username"]
    exempt = rules.is_exempt(ev, CFG["exempt_badges"], CFG["exempt_names"])
    if not stored and not store(ev):
        return
    db.clear_status(uid)
    if not STATE["running"]:  # durdurulmuş kanalın mesajları yalnızca kaydedilir (chat penceresi için)
        return
    if CFG["watch"]:  # izlenen kanal: kural, komut ve ceza yok; reklamsa ağdaki moderasyon kanallarında ban
        if not exempt:
            network([{"id": mid, "user_id": uid, "username": name, "content": text}], "")
        return
    if CFG["nick"] and rules.mentions(text, CFG["nick"]) and name.lower() != CFG["nick"].lower():
        notify("etiket", uid, name, text)
    if helper(ev):
        return
    bt = CFG["bots"]
    if bt["enabled"] and bt["welcome_enabled"] and name.lower() == bt["welcome_sender"].lower() \
            and (follower := rules.welcome_name(text, bt["welcome_text"])):  # takip karşılaması: yeni takipçinin geçmişine bak
        print(f"[takip] {follower}: geçmişi taranacak", flush=True)
        if bt["follow_check"]:
            _spawn(watch_follower, follower)
        queue_scan({"id": None, "user_id": None, "username": follower, "content": ""})
        return
    if not exempt:
        last = db.recent(2, uid)[:-1]
        if last and time.time() - last[0]["at"] > CFG["reset_seconds"]:  # uzun süre yazmayanın caps serisi baştan başlar
            db.reset(uid, "caps")
        me = {"id": mid, "user_id": uid, "username": name, "content": text, "reply": ev.get("reply_to")}
        b = CFG["bots"]
        found = b["enabled"] and rules.bot_hit(text, *rules.bot_patterns(b), b["similarity_percent"])
        if found:  # reklam botu: uyarı ya da sayaç yok, doğrudan ban
            kick.delete(mid)
            if b["max_messages"] and db.message_count(uid) > b["max_messages"]:  # eski kullanıcı: ban yerine incelemeye
                db.log(uid, name, "bot", 0, "delete", f"{found} (eski kullanıcı, ban atılmadı)", db.recent(5, uid), "open")
                print(f"[reklam botu] {name}: {text!r} -> '{found}', eski kullanıcı, silindi ve incelemeye alındı", flush=True)
                return
            db.log(uid, name, "bot", 0, "ban", found, [me])
            print(f"[reklam botu] {name}: {text!r} -> '{found}', ban", flush=True)
            kick.ban(uid, "Reklam botu")
            _auto_cross(uid, name, found)
            return
        check = _needs_check(ev)
        if check is not False:
            _spawn(first_message, me, bool(check))
            if check:  # silinecek: diğer kurallar aynı mesaja ayrıca ceza vermesin
                return
        if b["enabled"] and b["history_check"] and db.message_count(uid) == 1:  # kanaldaki ilk mesajı
            queue_scan(me)
        bl_on = CFG["blacklist"]["enabled"]
        hit = bl_on and rules.blacklist_hit(text, blacklist(), CFG["blacklist"]["allowed"])
        if hit and hit[0]["action"] == "dikkat":  # silinmez, ceza yok: chat penceresinde yeşil görünür, diğer kurallar sürer
            if hit[0].get("notify"):
                notify(f"yasaklı kelime: {hit[0]['word']}", uid, name, text)
            db.log(uid, name, "blacklist", 0, "dikkat", hit[1], [me])
            print(f"[yasaklı kelime] {name}: {text!r} -> '{hit[1]}', dikkat (işaretlendi)", flush=True)
        elif hit:
            entry, word = hit
            if entry.get("notify"):
                notify(f"yasaklı kelime: {entry['word']}", uid, name, text)
            # "Yalnızca sil" kelimeleri sayaca yazılmaz; diğerleri kullanıcının ihlal sayacını artırır.
            count = 0 if entry["action"] == "delete" else db.bump(uid, "blacklist")
            action = rules.blacklist_action(count, CFG["blacklist"]["strikes_before_timeout"], entry["action"])
            db.log(uid, name, "blacklist", count, action, word, [me])
            print(f"[yasaklı kelime] {name}: {text!r} -> '{word}' bulundu, ihlal #{count}, karar: {action}", flush=True)
            kick.delete(mid)
            if action == "timeout":
                # Kelimeye özel süre yalnızca "doğrudan timeout" için geçerli; standart cezanın timeout'u genel süreyi kullanır.
                minutes = entry["minutes"] if entry["action"] == "timeout" and entry["minutes"] else CFG["blacklist"]["timeout_minutes"]
                kick.timeout(uid, minutes, "Yasaklı kelime")
            elif action == "ban":
                kick.ban(uid, "Yasaklı kelime")
            return
        hit = bl_on and rules.blacklist_hit(text, blacklist(targeted=True), CFG["blacklist"]["allowed"])
        if hit:  # kelime tek başına serbest; birine yöneltilmiş mi, model ya da sen karar verirsin
            word = hit[1]
            if hit[0].get("notify"):
                notify(f"hedefli kelime: {hit[0]['word']}", uid, name, text)
            rows = db.recent(CFG["llm"]["context_messages"])
            if CFG["llm"]["enabled"]:
                print(f"[hedefli kelime] {name}: {text!r} -> '{word}', model yorumluyor...", flush=True)
                _spawn(llm.targeted, me, word, rows)
            else:
                print(f"[hedefli kelime] {name}: {text!r} -> '{word}', incelemeye alındı", flush=True)
                db.log(uid, name, "hedefli", 0, "inceleme", word, rows, "open")
        sp = CFG["spam"]
        if sp["enabled"] and len(rules.normalize(text).split()) >= sp["min_words"]:  # emote'lu/kısa mesaj sayılmaz
            # Son window_minutes dakikadaki benzer mesajlar sayılır; arada birkaç farklı mesaj yazmak seriyi bozmaz,
            # ama kişi iki benzer mesajın arasına SPAM_GAP'ten çok mesaj yazdıysa eskiler sayılmaz: sohbet ediyordur.
            # Son spam cezasından önceki mesajlar sayılmaz: timeout bitince eski mesajlar yüzünden hemen tekrar ceza yemesin.
            after = max(time.time() - sp["window_minutes"] * 60, db.last_log(uid, "spam"))
            same, gap = [], 0
            for m in reversed([m for m in db.since(uid, after) if m["id"] != mid]):
                if len(rules.normalize(m["content"]).split()) >= sp["min_words"] and rules.spam_similarity(m["content"], text) >= sp["similarity_percent"]:
                    same.insert(0, m)
                    gap = 0
                elif (gap := gap + 1) > SPAM_GAP:
                    break
            if same:
                print(f"[spam] {name}: {text!r} -> son {sp['window_minutes']} dk içinde {len(same)} benzer mesaj, sınır {sp['repeat_count'] - 1}", flush=True)
            if len(same) >= sp["repeat_count"] - 1:  # 3 mesaj = bu mesaj + 2 benzeri
                db.log(uid, name, "spam", len(same) + 1, "timeout", f"son {sp['window_minutes']} dk içinde {len(same) + 1} benzer mesaj",
                       same[-(sp["repeat_count"] - 1):] + [me])
                kick.timeout(uid, sp["timeout_minutes"], "Spam")
                if sp["warning"]:
                    kick.send(f"@{name} {sp['warning']}")
                return
        if CFG["caps"]["enabled"] and rules.is_caps(text, CFG["caps"]["min_letters"]):
            count = db.bump(uid, "caps")
            print(f"[caps] {name}: {text!r} -> ardışık caps #{count}", flush=True)
            if count >= CFG["caps"]["streak"]:
                db.log(uid, name, "caps", count, "timeout", "", db.recent(count, uid))
                db.reset(uid, "caps")
                kick.timeout(uid, CFG["caps"]["timeout_minutes"], "Sürekli büyük harf")
                if CFG["caps"]["warning"]:
                    kick.send(f"@{name} {CFG['caps']['warning']}")
                return
        else:
            db.reset(uid, "caps")
    if command(text, name):
        return
    if CFG["nick"] and rules.mentions(text, CFG["nick"]) and uid != ev["broadcaster"]["user_id"]:
        if CFG["llm"]["enabled"]:
            print(f"[etiket] {name}: {text!r} -> model yorumluyor...", flush=True)
            # Ayrı iş parçacığı: model saniyelerce sürer, bu sırada dinleyici ping'lere cevap verebilmeli.
            _spawn(llm.review, mid)
        else:  # model kapalıyken etiket, son mesajlarla birlikte panelin inceleme kuyruğuna düşer
            print(f"[etiket] {name}: {text!r} -> incelemeye alındı", flush=True)
            db.log(uid, name, "etiket", 0, "inceleme", "", db.recent(CFG["llm"]["context_messages"]), "open")
