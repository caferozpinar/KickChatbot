"""kicklog.com'dan kullanıcı geçmişi: bütün kanallardaki mesajları, ban/timeout'ları ve özet sayıları.
Resmi bir API değil: site değişirse bozulur."""
import datetime, json, time, urllib.error, urllib.parse, urllib.request

from . import SSL, current

SITE = "https://kicklog.com"


def _get(path, params=None):
    req = urllib.request.Request(SITE + path + ("?" + urllib.parse.urlencode(params) if params else ""), headers={"User-Agent": "kick-bot"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=20, context=SSL) as r:
                data = json.load(r)
            break
        except urllib.error.HTTPError as e:  # 429: site birkaç saniye beklememizi istiyor
            if e.code != 429 or attempt == 3:
                raise RuntimeError("kicklog: çok fazla istek, biraz sonra tekrar dene" if e.code == 429 else f"kicklog: HTTP {e.code}")
            time.sleep(min(float(e.headers.get("Retry-After") or 2), 10) + 0.5)
    if not data.get("success"):
        raise RuntimeError("kicklog: " + str(data.get("error") or "cevap alınamadı"))
    return data


_health = [0.0, False]  # [son bakılan an, arama bozuk mu]


def down():
    """Kicklog'un kendi durum sayfasına göre mesaj araması bozuk mu (siteye ulaşılamıyorsa da True). Yarım dakikada bir bakılır.
    Durum sayfası kalkar ya da değişirse False: aramalar eskisi gibi denenir."""
    if time.time() - _health[0] > 30:
        req = urllib.request.Request(SITE + "/health", headers={"User-Agent": "kick-bot"})
        try:
            try:
                with urllib.request.urlopen(req, timeout=10, context=SSL) as r:
                    body = r.read()
            except urllib.error.HTTPError as e:  # arıza varken 503 ile aynı JSON geliyor
                body = e.read()
            bad = json.loads(body)["checks"]["storage:elasticsearch"]["status"] == "fail"
        except OSError:
            bad = True
        except (ValueError, KeyError, TypeError):
            bad = False
        _health[:] = [time.time(), bad]
    return _health[1]


def known_down():
    """Panel için, istek atmadan: son iki dakikada bakıldıysa ve arama bozuksa True."""
    return _health[1] and time.time() - _health[0] < 120


_alive = 0.0  # aramanın çalıştığı son doğrulanan an


def _check_empty():
    """Kicklog'un araması bozulunca hata yerine "başarılı, 0 sonuç" dönüyor; buna inanılırsa mesajı olan takipçi banlanır.
    Boş cevapta kanalın kendi mesajları da sorulur: onlar da boşsa arama bozuktur. Doğrulama bir dakika geçerlidir."""
    global _alive
    if time.time() - _alive > 60:
        if not _get("/search/api", _params(channel=current()))["results"]:
            raise RuntimeError("kicklog: mesaj araması şu an çalışmıyor")
        _alive = time.time()


def _params(**extra):
    # Site bitiş tarihini UTC'ye göre en çok yarın kabul ediyor; yerel tarih gece yarısından sonra bir gün ileri olur.
    end = datetime.datetime.now(datetime.timezone.utc).date() + datetime.timedelta(days=1)
    return {"startDate": "2023-01-01",  # Kick 2023 başında açıldı; öncesinde kayıt yok
             "endDate": end.isoformat(), **extra}


def _next(data, params):
    """Sonraki sayfa varsa imleci params'a yazar ve True döner."""
    cur = data["pagination"].get("nextCursor")
    if not (data["pagination"].get("hasNext") and cur):
        return False
    params.update(cursorTs=cur["ts"], **({"cursorDocId": cur["docId"]} if cur.get("docId") else {}))
    return True


def _same(sender, username, user_id):
    """İsim araması benzer adları da getirebilir; kimlik biliniyorsa kimlik, yoksa ad tutmalı."""
    if user_id is not None:
        return sender.get("id") == user_id
    return username.lower() in (str(sender.get("username", "")).lower(), str(sender.get("slug", "")).lower())


def epoch(iso):
    return datetime.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def _row(r):
    s, rt = r["sender"], r.get("reply_to") or {}
    return {"reply": json.dumps({"id": str(rt["message_id"]), "username": rt.get("sender_username") or "", "content": rt.get("content") or ""},
                                ensure_ascii=False) if rt.get("message_id") else None,
            "id": r["kick_message_id"], "user_id": s.get("id"), "username": s["username"], "content": r["content"],
            "channel": r.get("channel_slug", ""), "at": r["createdAt"], "deleted": bool(r.get("is_deleted")),
            "color": s.get("color") or "", "badges": [b.get("type") for b in s.get("badges") or []]}


def channel(slug, cursor=None):
    """Kanalın bütün kullanıcılarından en yeni 50 mesaj (cursor: daha eskiler): (satırlar, sonraki imleç ya da None)."""
    params = _params(channel=slug, **(cursor or {}))
    data = _get("/search/api", params)
    rows = [_row(r) for r in data["results"] if r.get("kick_message_id")]
    return rows, ({k: params[k] for k in ("cursorTs", "cursorDocId") if k in params} if _next(data, params) else None)


def search(username, user_id=None, cursor=None, pages=2, channel=None):
    """Kullanıcının bütün kanallardaki mesajları, en yeni başta: ([{id, user_id, username, content, channel, at, deleted, deleted_at}], sonraki imleç ya da None).
    user_id bilinmiyorsa ada göre eşlenir."""
    if down():
        raise RuntimeError("kicklog: mesaj araması şu an çalışmıyor")
    params, out = _params(username=username, **({"channel": channel} if channel else {}), **(cursor or {})), []
    for page in range(pages):
        if page:
            time.sleep(1)
        data = _get("/search/api", params)
        if not data["results"]:
            _check_empty()
        out += [_row(r) for r in data["results"] if _same(r["sender"], username, user_id)]
        if not _next(data, params):
            return out, None
    return out, {k: params[k] for k in ("cursorTs", "cursorDocId") if k in params}


def history(username, user_id=None, pages=2):
    """Kullanıcının BAŞKA kanallardaki en yeni mesajları (en çok pages x 50)."""
    return [r for r in search(username, user_id, pages=pages)[0] if r["channel"].lower() != current()]


def bans(username, pages=5):
    """Kicklog'un gördüğü ban ve timeout'lar, en yeni başta."""
    out = []
    for page in range(1, pages + 1):
        data = _get(f"/user/{urllib.parse.quote(username.lower())}/bans/api", {"page": page})
        out += data["bans"]
        if page >= (data.get("totalPages") or 1):
            return out
        time.sleep(1)
    return out


def stats(username):
    return _get(f"/user/{urllib.parse.quote(username.lower())}/stats/api")["stats"]


def channel_bans(chatroom_id, pages=50):
    """Kanalda atılan kalıcı banlar (timeout'lar hariç), en yeni başta: [{id, username, at, by, removed, unbanned_by, ended}].
    removed: ban sonradan açıldı; ended: açıldığı an."""
    out = []
    for page in range(1, pages + 1):
        data = _get(f"/api/bans/channel/{int(chatroom_id)}", {"page": page, "limit": 100})
        out += [{"id": b["_id"], "username": b["username"], "at": epoch(b["createdAt"]), "by": b.get("moderator_username") or "",
                 "removed": b.get("ban_status") == "removed", "unbanned_by": b.get("unbanned_by_username") or "",
                 "ended": epoch(b["ended_at"]) if b.get("ended_at") else None}
                for b in data.get("bans") or [] if b.get("action") == "ban" and b.get("is_permanent")]
        if page >= (data.get("totalPages") or 1):
            break
        time.sleep(1)
    return out
