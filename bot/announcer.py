"""Yayın açıkken duyuruları rastgele sırayla, tekrar aralığı sınırlarıyla atar. Her kanalın kendi duyuruları ve takvimi vardır."""
import random, time, traceback

from . import CFG, CURRENT, STATE, channel, db, kick, slugs


SERIES_GAP = 2  # duyurunun devam mesajları arasındaki saniye


def pick(last, now, rmin, rmax):
    """last: her duyurunun son atılma zamanı. Süresi dolan (max) öncelikli, yoksa min'i geçenlerden rastgele."""
    overdue = [i for i, t in enumerate(last) if now - t >= rmax]
    ready = overdue or [i for i, t in enumerate(last) if now - t >= rmin]
    return random.choice(ready) if ready else None


def gap(c, rate):
    """İki duyuru arası saniye. Yoğunluğa göre açıksa dakikada 0 mesajda normal aralık, busy_per_minute ve üstünde yoğun aralık, arası doğrusal."""
    if not c["adaptive"]:
        return c["gap_minutes"] * 60
    k = min(rate / c["busy_per_minute"], 1)
    return (c["gap_minutes"] - k * (c["gap_minutes"] - c["busy_gap_minutes"])) * 60


def turn(last, on, mode):
    """Bağlamdaki kanal için bir tur: yayın durumunu okur, sırası gelen duyuruyu atar. Bir sonraki tura kadar beklenecek saniye."""
    c = CFG["announcements"]
    try:
        try:
            if on:
                STATE["live"] = kick.is_live()
        except Exception:
            if mode != "on":  # elle açıkken yayın durumu okunamasa da duyuru atılır
                raise
        items = [m for m in c["messages"] if m["active"]]
        if on and mode != "off" and (STATE["live"] or mode == "on") and items:
            i = pick([last.get(m["text"], 0.0) for m in items], time.time(),
                     c["repeat_min_minutes"] * 60, c["repeat_max_minutes"] * 60)
            if i is not None:
                kick.send(items[i]["text"])
                last[items[i]["text"]] = time.time()
                for part in items[i]["more"]:  # devam mesajları: arka arkaya, chat okunabilsin diye kısa arayla
                    time.sleep(SERIES_GAP)
                    kick.send(part)
    except Exception as e:  # ağ hatasında bir sonraki turda tekrar dene
        STATE["error"] = f"{time.strftime('%H:%M')} duyuru: {e}"
        traceback.print_exc()


def run():
    last, wake, seen = {}, {}, {}  # kanal -> {duyuru metni: son atılma}; kanal -> (son tur zamanı, o turdaki (çalışıyor, mod)); kanal -> son yayın sorgusu
    while True:
        for slug in slugs():
            CURRENT.set(slug)
            key = (STATE["running"] and channel() is not None and not CFG["watch"] and CFG["announcements"]["enabled"], STATE["announce"])  # izlenen kanala ve kapalı modülde duyuru atılmaz
            if not STATE["running"]:
                STATE["live"] = None
            elif not key[0] and time.time() - seen.get(slug, 0) >= 60:  # duyuru kapalıyken de yayın izlenir: başlangıç saati kaydolsun
                seen[slug] = time.time()
                try:
                    STATE["live"] = kick.is_live()
                except Exception:
                    STATE["live"] = None
            at, was = wake.get(slug, (0, None))
            # Bekleme her saniye yeniden hesaplanır: chat yoğunlaşınca uzun bekleme kısalır. Başlat'a basılınca ya da mod değişince beklenmez
            a = CFG["announcements"]
            wait = gap(a, db.rate() if a["adaptive"] else 0) if key[0] else 10
            if time.time() >= at + wait or was != key:
                turn(last.setdefault(slug, {}), *key)
                wake[slug] = (time.time(), key)
        time.sleep(1)
