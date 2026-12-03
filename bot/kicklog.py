"""kicklog.com'dan kullanıcı geçmişi: bu kanaldaki eski mesajlar veritabanına eklenir, diğer kanallardaki mesajlar ve banlar gösterilir.
Resmi bir API değil: site değişirse bozulur. Aynı mesaj Kick kimliğiyle eşleşir, iki kez yazılmaz."""
import datetime, json, time, urllib.error, urllib.parse, urllib.request

from . import SSL, current, db

SITE = "https://kicklog.com"
PAGES = 20  # elle çekmede istek başına en çok 20 x 50 mesaj; siteye yük bindirmesin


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


def _params(**extra):
    return {"startDate": "2020-01-01", "endDate": (datetime.date.today() + datetime.timedelta(days=1)).isoformat(), **extra}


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


def history(username, user_id=None, pages=2):
    """Kullanıcının BAŞKA kanallardaki en yeni mesajları (en çok pages x 50): [{id, user_id, username, content, channel, at}].
    user_id bilinmiyorsa (takip karşılaması) ada göre eşlenir ve kimlik sonuçtan alınır."""
    params, out = _params(username=username), []
    for page in range(pages):
        if page:
            time.sleep(1)
        data = _get("/search/api", params)
        out += [{"id": r["kick_message_id"], "user_id": r["sender"].get("id"), "username": r["sender"]["username"],
                 "content": r["content"], "channel": r.get("channel_slug", ""), "at": r["createdAt"]}
                for r in data["results"] if _same(r["sender"], username, user_id) and r.get("channel_slug", "").lower() != current()]
        if not _next(data, params):
            break
    return out


def bans(username):
    """Kicklog'un gördüğü ban ve timeout'lar, en yeni başta (ilk sayfa)."""
    return _get(f"/user/{urllib.parse.quote(username.lower())}/bans/api", {"page": 1})["bans"]


def others(user_id, username):
    """Diğer kanallar: her kanal için son mesajlardaki sayısı, son mesajlar ve o kanaldaki ban/timeout geçmişi."""
    rows, out = history(username, user_id), {}
    blank = lambda ch: {"channel": ch, "messages": 0, "last": None, "sample": [], "bans": []}
    for r in rows:
        c = out.setdefault(r["channel"].lower(), blank(r["channel"]))
        c["messages"] += 1
        c["last"] = c["last"] or r["at"]
        if len(c["sample"]) < 5:
            c["sample"].append(r["content"])
    time.sleep(1)
    for b in bans(username):
        if b.get("channel_slug", "").lower() != current():
            out.setdefault(b["channel_slug"].lower(), blank(b["channel_slug"]))["bans"].append(
                {k: b.get(k) for k in ("banned_by", "permanent", "duration", "reason", "ban_status", "unbanned_by", "createdAt")})
    latest = lambda c: max([c["last"] or ""] + [b["createdAt"] or "" for b in c["bans"]])
    return {"scanned": len(rows), "channels": sorted(out.values(), key=latest, reverse=True)}


def pull(user_id, username, pages=PAGES):
    """Kullanıcının bu kanaldaki mesajlarını en yeniden geriye çeker: {'fetched': gelen, 'added': yeni eklenen}.
    Bir sayfanın hepsi zaten kayıtlıysa bilinen en eski mesajın gerisinden devam eder (tekrar çekince daha eskiler gelir)."""
    slug = current()
    params = _params(username=username, channel=slug)
    fetched = added = 0
    jumped = False
    for page in range(pages):
        if page:
            time.sleep(1)
        data = _get("/search/api", params)
        rows = [(r["kick_message_id"], r["sender"]["username"], r["content"], bool(r.get("is_deleted")),
                 datetime.datetime.fromisoformat(r["createdAt"].replace("Z", "+00:00")).timestamp())
                for r in data["results"]
                if r.get("kick_message_id") and r["sender"].get("id") == user_id and r.get("channel_slug", "").lower() == slug]
        fetched += len(rows)
        new = db.import_messages(user_id, rows)
        added += new
        if not _next(data, params):
            break
        if rows and not new and not jumped:  # bu sayfa zaten kayıtlı: bildiğimiz en eski mesajın gerisinden devam et
            jumped = True
            params.pop("cursorDocId", None)
            params["cursorTs"] = min(params["cursorTs"], int(db.oldest(user_id) * 1000))
    return {"fetched": fetched, "added": added}
