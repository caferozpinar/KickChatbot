"""kicklog.com'dan bir kullanıcının bu kanaldaki eski mesajlarını çeker ve veritabanına ekler.
Resmi bir API değil: site değişirse bozulur. Aynı mesaj Kick kimliğiyle eşleşir, iki kez yazılmaz."""
import datetime, json, time, urllib.error, urllib.parse, urllib.request

from . import current, db

URL = "https://kicklog.com/search/api?"
PAGES = 20  # istek başına en çok 20 x 50 mesaj; siteye yük bindirmesin


def _get(params):
    req = urllib.request.Request(URL + urllib.parse.urlencode(params), headers={"User-Agent": "kick-bot"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                data = json.load(r)
            break
        except urllib.error.HTTPError as e:  # 429: site birkaç saniye beklememizi istiyor
            if e.code != 429 or attempt == 3:
                raise RuntimeError("kicklog: çok fazla istek, biraz sonra tekrar dene" if e.code == 429 else f"kicklog: HTTP {e.code}")
            time.sleep(min(float(e.headers.get("Retry-After") or 2), 10) + 0.5)
    if not data.get("success"):
        raise RuntimeError("kicklog: " + str(data.get("error") or "cevap alınamadı"))
    return data


def history(user_id, username, pages=2):
    """Kullanıcının BAŞKA kanallardaki en yeni mesajları (en çok pages x 50): [{id, user_id, username, content, channel}]."""
    params = {"username": username, "startDate": "2020-01-01",
              "endDate": (datetime.date.today() + datetime.timedelta(days=1)).isoformat()}
    out = []
    for page in range(pages):
        if page:
            time.sleep(1)
        data = _get(params)
        out += [{"id": r["kick_message_id"], "user_id": user_id, "username": r["sender"]["username"],
                 "content": r["content"], "channel": r.get("channel_slug", "")}
                for r in data["results"] if r["sender"].get("id") == user_id and r.get("channel_slug", "").lower() != current()]
        cur = data["pagination"].get("nextCursor")
        if not (data["pagination"].get("hasNext") and cur):
            break
        params.update(cursorTs=cur["ts"], **({"cursorDocId": cur["docId"]} if cur.get("docId") else {}))
    return out


def pull(user_id, username):
    """Kullanıcının bu kanaldaki mesajlarını en yeniden geriye çeker: {'fetched': gelen, 'added': yeni eklenen}."""
    slug = current()
    params = {"username": username, "channel": slug, "startDate": "2020-01-01",
              "endDate": (datetime.date.today() + datetime.timedelta(days=1)).isoformat()}
    fetched = added = 0
    jumped = False
    for page in range(PAGES):
        if page:
            time.sleep(1)
        data = _get(params)
        rows = [(r["kick_message_id"], r["sender"]["username"], r["content"], bool(r.get("is_deleted")),
                 datetime.datetime.fromisoformat(r["createdAt"].replace("Z", "+00:00")).timestamp())
                for r in data["results"]
                # isim araması başka birini de getirebilir; kimlik ve kanal tutmalı
                if r.get("kick_message_id") and r["sender"].get("id") == user_id and r.get("channel_slug", "").lower() == slug]
        fetched += len(rows)
        new = db.import_messages(user_id, rows)
        added += new
        cur = data["pagination"].get("nextCursor")
        if not (data["pagination"].get("hasNext") and cur):
            break
        params.update(cursorTs=cur["ts"], **({"cursorDocId": cur["docId"]} if cur.get("docId") else {}))
        if rows and not new and not jumped:  # bu sayfa zaten kayıtlı: bildiğimiz en eski mesajın gerisinden devam et
            jumped = True
            params.pop("cursorDocId", None)
            params["cursorTs"] = min(params["cursorTs"], int(db.oldest(user_id) * 1000))
    return {"fetched": fetched, "added": added}
