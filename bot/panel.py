"""Yerel yönetim paneli: ayarlar, inceleme kuyruğu ve elle aksiyon. Yalnızca bu bilgisayardan erişilir."""
import http.server, json, os, re, threading, time, urllib.parse
from pathlib import Path

from . import autostart, CFG, CURRENT, ROOT, STATE, VERSION, channel, db, kick, kicklog, llm, moderation, rules, save, select, selected, set_running, slugs, validate

PORT = 8765
PAGE = Path(__file__).with_name("panel.html")
CHAT = Path(__file__).with_name("chat.html")


def state():
    return {"config": dict(CFG), "open": db.open_count(), "notes": list(moderation.NOTES),
            "status": {**STATE, "logged_in": kick.logged_in(), "has_app": kick.has_app(), "autostart": autostart.enabled(), "redirect": kick.REDIRECT, "scopes": kick.SCOPES}}


def violations(query):
    status = "open" if query.get("status") == ["open"] else None
    return [{**dict(v), "evidence": json.loads(v["evidence"])} for v in db.violations(200, status)]


def log_page(query):
    before = int(query["before"][0]) if query.get("before") else None
    return [{**dict(v), "evidence": json.loads(v["evidence"])} for v in db.log_page(before, query.get("q", [""])[0][:50])]


def user_history(query):
    if query.get("ch"):  # chat penceresi başka bir kanalın kullanıcısını sorabilir
        _use(query["ch"][0])
    h = db.history(int(query["id"][0]))
    return {"violations": [{**dict(v), "evidence": json.loads(v["evidence"])} for v in h["violations"]],
            "messages": [dict(m) for m in h["messages"]]}


def kicklog_pull(body):
    """Kullanıcı detayı açılınca: bu kanaldaki son 100 mesaj eklenir, others ise diğer kanallardaki durum da döner. all: 1000'e kadar eski mesaj."""
    if body.get("ch"):
        _use(body["ch"])
    uid, name = int(body["user_id"]), str(body["username"])[:60]
    got = kicklog.pull(uid, name, kicklog.PAGES if body.get("all") else 2)
    if body.get("others"):
        got["others"] = kicklog.others(uid, name)
    return got


def profile(body):
    """Kullanıcı profili: bütün kanallardaki mesajları (silinenler işaretli) ve ban/timeout'ları.
    Kaynaklar: botun kendi kanallarındaki kayıtları ve kicklog.com. channel ya da cursor verilirse yalnızca kicklog'dan
    o kanalın / daha eski mesajlar gelir."""
    name = str(body["name"]).strip().lstrip("@")
    if not re.fullmatch(r"[\w.-]{1,50}", name):
        raise ValueError("Geçerli bir kullanıcı adı yaz")
    cursor, only = body.get("cursor"), str(body.get("channel") or "").lower()
    if only and not re.fullmatch(r"[\w-]{1,50}", only):
        raise ValueError("Geçersiz kanal")
    if cursor is not None and not (isinstance(cursor, dict) and all(k in ("cursorTs", "cursorDocId") for k in cursor)):
        raise ValueError("Geçersiz imleç")
    out, uid, mine = {"name": name, "messages": [], "events": [], "cursor": None, "stats": None, "errors": [], "channels": slugs()}, None, {}
    first = not cursor and not only
    if first:
        for slug in slugs():
            token = CURRENT.set(slug)
            try:
                u = db.find_user(name)
                if not u:
                    continue
                uid, out["name"] = u["user_id"], u["username"]
                h = db.history(uid)
            finally:
                CURRENT.reset(token)
            for m in h["messages"]:
                mine[m["id"]] = {"id": m["id"], "channel": slug, "at": m["at"], "content": m["content"], "deleted": bool(m["deleted"]), "source": "bot"}
            out["events"] += [{"channel": slug, "at": v["at"], "kind": v["action"], "rule": v["rule"], "detail": v["detail"], "source": "bot"} for v in h["violations"]]
    out["user_id"] = uid
    try:
        rows, out["cursor"] = kicklog.search(name, body.get("user_id") if isinstance(body.get("user_id"), int) else uid, cursor, pages=2 if cursor else 4, channel=only or None)
        for slug in {r["channel"].lower() for r in rows} & set(slugs()):  # kendi kanallarındaki mesajlar kayda da eklenir
            token = CURRENT.set(slug)
            try:
                for r in rows:
                    if r["channel"].lower() == slug and r["user_id"]:
                        db.import_messages(r["user_id"], [(r["id"], r["username"], r["content"], r["deleted"], kicklog.epoch(r["at"]))])
            finally:
                CURRENT.reset(token)
        for r in rows:
            m = mine.setdefault(r["id"], {"id": r["id"], "channel": r["channel"].lower(), "at": kicklog.epoch(r["at"]), "content": r["content"], "deleted": False, "source": "kicklog"})
            m["deleted"] = m["deleted"] or r["deleted"]
            out["name"] = r["username"]
        if first:
            time.sleep(1)
            out["events"] += [{"channel": b["channel_slug"].lower(), "at": kicklog.epoch(b["createdAt"]), "kind": "ban" if b.get("permanent") else "timeout",
                               "minutes": b.get("duration"), "by": b.get("banned_by"), "status": b.get("ban_status"), "unbanned_by": b.get("unbanned_by"),
                               "reason": b.get("reason"), "source": "kicklog"} for b in kicklog.bans(name)]
            out["stats"] = kicklog.stats(name)
    except (RuntimeError, OSError, ValueError, KeyError) as e:  # kicklog'a ulaşılamasa da botun kendi kayıtları gösterilir
        out["errors"].append(str(e) if str(e).startswith("kicklog") else f"kicklog: {e}")
    out["messages"] = sorted(mine.values(), key=lambda m: m["at"], reverse=True)
    out["events"].sort(key=lambda e: e["at"], reverse=True)
    return out


def test(body):
    text = str(body["text"])
    hit, soft = rules.blacklist_hit(text, moderation.blacklist(), CFG["blacklist"]["allowed"]), rules.blacklist_hit(text, moderation.blacklist(targeted=True), CFG["blacklist"]["allowed"])
    return {"word": hit and hit[1], "action": hit and hit[0]["action"], "targeted": soft and soft[1],
            "caps": rules.is_caps(text, CFG["caps"]["min_letters"])}


def spam_test(body):
    """İki metnin benzerliği ve bu benzerlikte spam sayacına ne olacağı."""
    pct = rules.spam_similarity(str(body["a"]), str(body["b"]))
    return {"percent": pct, "similar": pct >= CFG["spam"]["similarity_percent"]}


def bot_test(body):
    b = CFG["bots"]
    return {"found": rules.bot_hit(str(body["text"]), *rules.bot_patterns(b), b["similarity_percent"])}


def _use(slug):
    """Chat penceresi isteği: verilen kanalın bağlamında çalışır. Listede olmayan kanal reddedilir."""
    slug = str(slug).lower()
    if slug not in slugs():
        raise ValueError("Kanal listede yok")
    CURRENT.set(slug)


def channels_state():
    """Chat penceresinin sütun başlıkları."""
    out = []
    for c in list(ROOT["channels"]):
        CURRENT.set(c["slug"].lower())
        out.append({"slug": c["slug"], "running": STATE["running"], "chat": STATE["chat"], "live": STATE["live"], "dry_run": CFG["dry_run"], "cross_ban": CFG["cross_ban"], "watch": CFG["watch"]})
    return out


def feed(query):
    _use(query["ch"][0])
    return db.feed(int(query.get("after", ["0"])[0]))


def cross_ban(uid, name, source):
    """Kullanıcıyı cross ban'e katılan bütün kanallarda banlar (kaynak kanal da katılıyor olmalı).
    Her kanal kendi yazdırma moduna uyar; bir kanaldaki hata (ör. orada moderatör değilsin) diğerlerini durdurmaz."""
    if not CFG["cross_ban"]:
        raise ValueError("Bu kanal cross ban'e katılmıyor; Genel sayfasından aç")
    done, dry, failed = [], [], []
    for c in list(ROOT["channels"]):
        CURRENT.set(c["slug"].lower())
        if not CFG["cross_ban"] or CFG["watch"]:  # izlenen kanalda ban yetkisi yok
            continue
        try:
            kick.ban(uid, f"Cross ban ({source})")
            db.log(uid, name, "panel", 0, "ban", f"cross ban, kaynak: {source}", [])
            (dry if CFG["dry_run"] else done).append(c["slug"])
        except Exception as e:
            failed.append({"slug": c["slug"], "error": str(e)[:200]})
    CURRENT.set(source.lower())
    return {"done": done, "dry": dry, "failed": failed}


def _not_watch():
    if CFG["watch"]:
        raise ValueError("Bu kanal izleme modunda: moderatör olmadığın için silme, timeout ve ban yapılamaz")


def chat_action(body):
    """Chat penceresinden hızlı aksiyon. Hedef, o kanalın kayıtlı bir mesajı ya da o kanalda yazmış bir kullanıcı olmak zorunda."""
    _use(body["ch"])
    act, dry = body["action"], CFG["dry_run"]
    if act == "send":  # senin hesabınla chate mesaj
        text = str(body["text"]).strip()
        if not 0 < len(text) <= 500:
            raise ValueError("Mesaj boş ya da 500 karakterden uzun")
        kick.send(text)
        return {"dry": dry}
    _not_watch()
    if act == "delete":
        row = db.message(str(body["message_id"]))
        if row is None:
            raise ValueError("Mesaj bu kanalda yok")
        kick.delete(row["id"])
        db.log(row["user_id"], row["username"], "panel", 0, "delete", "chat penceresi", [row])
        return {"dry": dry}
    uid = int(body["user_id"])
    last = db.recent(1, uid)
    if not last:
        raise ValueError("Kullanıcı bu kanalda yazmamış")
    name = last[0]["username"]
    if act == "timeout":
        minutes = int(body["minutes"])
        if not 1 <= minutes <= 10080:
            raise ValueError("Süre 1 ile 10080 dakika arasında olmalı")
        kick.timeout(uid, minutes, "Chat penceresi")
        db.log(uid, name, "panel", 0, "timeout", f"{minutes} dk, chat penceresi", [])
    elif act == "ban":
        kick.ban(uid, "Chat penceresi")
        db.log(uid, name, "panel", 0, "ban", "chat penceresi", [])
    elif act == "crossban":
        return {"cross": cross_ban(uid, name, body["ch"])}
    elif act == "unban":
        kick.unban(uid)
    else:
        raise ValueError("Bilinmeyen aksiyon")
    return {"dry": dry}


def action(body):
    """Bir kayıt üzerinden elle aksiyon. Hedef, o kaydın kanıtındaki bir mesaj ya da kullanıcı olmak zorunda."""
    if body["action"] == "reset_user":  # Kullanıcılar sayfasından: kayıtla ilgisiz, yalnızca sayaç sıfırlama
        return db.reset(int(body["user_id"]))
    v = db.violation(int(body["id"]))
    if v is None:
        raise ValueError("Kayıt bulunamadı")
    evidence, act = json.loads(v["evidence"]), body["action"]
    if act in ("delete", "timeout", "ban", "unban", "crossban"):
        _not_watch()
    users = {v["user_id"]: v["username"], **{m["user_id"]: m["username"] for m in evidence}}
    dry = " (yazdırma modu, uygulanmadı)" if CFG["dry_run"] else ""
    if act in ("close", "reopen"):
        db.annotate(v["id"], status="done" if act == "close" else "open")
        return
    if act == "teach":  # modelin öğrendiği örnek: bu kaydın mesajı kişiye yönelik miydi?
        if v["rule"] != "hedefli" or body["label"] not in ("kisi", "serbest"):
            raise ValueError("Bu kayıt öğretilemez")
        note = str(body.get("note") or "").strip()[:200]
        db.teach(llm.mask(evidence[-1:], CFG["nick"])[0][0][1], body["label"], note)  # hedefli kayıtta son mesaj, karar verilen mesajdır
        return db.annotate(v["id"], "Öğretildi: " + ("kişiye yönelik" if body["label"] == "kisi" else "kişiye yönelik değil")
                           + (f" ({note})" if note else ""))
    if act == "delete":
        msg = next((m for m in evidence if m["id"] == body["message_id"]), None)
        if msg is None:
            raise ValueError("Mesaj bu kayda ait değil")
        kick.delete(msg["id"])
        note = f"{msg['username']} mesajı silindi: {msg['content'][:80]}"
        db.log(msg["user_id"], msg["username"], "panel", 0, "delete", "", [msg])  # elle alınan aksiyonlar da kullanıcı özetine girsin
    else:
        uid = body["user_id"]
        if uid not in users:
            raise ValueError("Kullanıcı bu kayda ait değil")
        if act == "timeout":
            minutes = int(body["minutes"])
            if not 1 <= minutes <= 10080:
                raise ValueError("Süre 1 ile 10080 dakika arasında olmalı")
            kick.timeout(uid, minutes, "Panel")
            note = f"{users[uid]}: {minutes} dk timeout"
            db.log(uid, users[uid], "panel", 0, "timeout", f"{minutes} dk", [])
        elif act == "ban":
            kick.ban(uid, "Panel")
            note = f"{users[uid]}: kalıcı ban"
            db.log(uid, users[uid], "panel", 0, "ban", "", [])
        elif act == "crossban":
            r = cross_ban(uid, users[uid], channel()["slug"])
            note = f"{users[uid]}: cross ban → " + ", ".join(r["done"] + [s + " (yazdırma)" for s in r["dry"]] + [f["slug"] + " (hata)" for f in r["failed"]])
            db.annotate(v["id"], note)
            return {"cross": r}
        elif act == "unban":
            kick.unban(uid)
            note = f"{users[uid]}: timeout/ban kaldırıldı"
        elif act == "reset":
            db.reset(uid)
            note, dry = f"{users[uid]}: sayaçlar sıfırlandı", ""
        else:
            raise ValueError("Bilinmeyen aksiyon")
    db.annotate(v["id"], note + dry)


def run(body):
    """Başlat / durdur."""
    if body["on"] and not (channel() and channel()["chatroom_id"]):
        raise ValueError("Önce Kurulum sayfasından kanalını ve chat odasını bağla")
    set_running(bool(body["on"]))


def announce(body):
    """Duyuru modu: auto (yayın durumuna göre) | on (yayın kapalıyken de) | off (hiç)."""
    if body["mode"] not in ("auto", "on", "off"):
        raise ValueError("Geçersiz duyuru modu")
    STATE["announce"] = body["mode"]


_bye = None


def bye(body):
    """Sekme kapandı: 8 sn içinde panel yeniden istek atmazsa (sayfa yenileme değilse) uygulamayı kapatır."""
    global _bye
    if _bye:
        _bye.cancel()
    _bye = threading.Timer(8, os._exit, [0])
    _bye.start()


def login(body):
    try:
        return {"url": kick.login_start(str(body.get("client_id") or ""), str(body.get("client_secret") or ""),
                                        f"http://localhost:{PORT}/#kurulum")}
    except OSError:
        raise ValueError("8080 numaralı bağlantı noktası başka bir program tarafından kullanılıyor; o programı kapatıp yeniden dene")


def set_autostart(body):
    try:
        autostart.set_enabled(bool(body["on"]))
    except OSError as e:
        raise ValueError(f"Otomatik başlatma ayarlanamadı: {e}")


def quit_app(body):
    threading.Timer(0.3, os._exit, [0]).start()  # cevap gittikten sonra kapan


ROUTES = {"/api/check": lambda b: validate(b) and None, "/api/config": save, "/api/select": lambda b: select(str(b["slug"])), "/api/action": action, "/api/test": test, "/api/run": run, "/api/login": login,
          "/api/quit": quit_app, "/api/announce": announce, "/api/spamtest": spam_test, "/api/chat": chat_action, "/api/bottest": bot_test, "/api/bye": bye, "/api/kicklog": kicklog_pull, "/api/autostart": set_autostart, "/api/profile": profile, "/api/resolve": lambda b: {"broadcaster_user_id": kick.resolve(str(b["slug"]))}}


class Handler(http.server.BaseHTTPRequestHandler):
    def _local(self):
        CURRENT.set(selected())  # panel her istekte düzenlenen kanalın ayarı ve kayıtlarıyla çalışır
        # Başka bir sitenin tarayıcı üzerinden panele istek atmasını engelle (DNS rebinding / CSRF).
        ok = self.headers.get("Host", "").rsplit(":", 1)[0] in ("localhost", "127.0.0.1")
        if not ok:
            self._json(403, {"error": "Yalnızca localhost"})
        return ok

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._local():
            return
        url = urllib.parse.urlparse(self.path)
        if _bye and url.path in ("/api/state", "/api/feed"):  # panel yenilendi ya da chat penceresi hâlâ açık: kapanma
            _bye.cancel()
        if url.path in ("/", "/chat"):
            body = (PAGE if url.path == "/" else CHAT).read_bytes().replace(b"{{VERSION}}", VERSION.encode())
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif url.path == "/api/state":
            self._json(200, state())
        elif url.path == "/api/users":
            self._json(200, [dict(u) for u in db.users(urllib.parse.parse_qs(url.query).get("q", [""])[0][:50])])
        elif url.path == "/api/user":
            try:
                self._json(200, user_history(urllib.parse.parse_qs(url.query)))
            except (KeyError, ValueError, IndexError):
                self._json(400, {"error": "Geçersiz istek"})
        elif url.path in ("/api/emotes", "/api/badges"):
            try:
                q = urllib.parse.parse_qs(url.query)
                if q.get("ch"):  # chat penceresi her kanalın kendi emote ve rozetlerini ister
                    _use(q["ch"][0])
                self._json(200, kick.emote_groups() if url.path == "/api/emotes" else kick.subscriber_badges())
            except Exception as e:
                self._json(502, {"error": str(e)})
        elif url.path == "/api/log":
            try:
                self._json(200, log_page(urllib.parse.parse_qs(url.query)))
            except ValueError:
                self._json(400, {"error": "Geçersiz istek"})
        elif url.path == "/api/channels":
            self._json(200, channels_state())
        elif url.path == "/api/feed":
            try:
                self._json(200, feed(urllib.parse.parse_qs(url.query)))
            except (KeyError, ValueError, IndexError) as e:
                self._json(400, {"error": str(e) or "Geçersiz istek"})
        elif url.path == "/api/violations":
            self._json(200, violations(urllib.parse.parse_qs(url.query)))
        else:
            self._json(404, {"error": "Yok"})

    def do_POST(self):
        if not self._local():
            return
        handler = ROUTES.get(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        # JSON şartı: başka sitelerdeki formlar bu içerik türüyle istek gönderemez.
        if handler is None or not self.headers.get("Content-Type", "").startswith("application/json") \
                or not 0 < length <= 1_000_000:
            return self._json(400, {"error": "Geçersiz istek"})
        try:
            self._json(200, handler(json.loads(self.rfile.read(length))) or {"ok": True})
        except (ValueError, KeyError, TypeError) as e:
            self._json(400, {"error": str(e)})
        except Exception as e:  # Kick API hatası gibi; panelde gösterilir
            self._json(502, {"error": str(e)})

    def log_message(self, *a):
        pass


def server():
    """Yalnızca bu bilgisayardan erişilir. Port doluysa OSError verir (uygulama zaten açık)."""
    class Server(http.server.ThreadingHTTPServer):
        # Windows'ta bu seçenek aynı porta ikinci bir uygulamanın bağlanmasına izin verir; Linux'ta ise
        # kapatıp hemen yeniden açabilmek için gerekir.
        allow_reuse_address = os.name != "nt"
    return Server(("127.0.0.1", PORT), Handler)
