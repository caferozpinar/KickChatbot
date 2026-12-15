"""kick-bot [run | log | listen]"""
import json, os, queue, sys, threading, time, traceback, webbrowser

from . import CURRENT, DATA, ROOT, STATE, VERSION, channel, db, kick, selected, slugs


def open_panel(url):
    if getattr(sys, "frozen", False) and "LD_LIBRARY_PATH" in os.environ:
        # Paketlenmiş uygulama kendi kütüphane klasörünü ortama yazar; tarayıcıyı açan sistem komutları
        # (xdg-open, /bin/sh) bu kütüphanelerle çalışamaz. Alt süreçler için eski değere dön.
        os.environ["LD_LIBRARY_PATH"] = os.environ.get("LD_LIBRARY_PATH_ORIG", "")
    webbrowser.open(url)


def rooms():
    """Dinlenecek chat odaları: chat odası bağlı bütün kanallar ({chatroom_id: kanal}). Durdurulmuş kanal da dinlenir,
    mesajları chat penceresi için kaydedilir ama moderasyon uygulanmaz."""
    return {c["chatroom_id"]: c["slug"].lower() for c in ROOT["channels"] if c["chatroom_id"]}


def chat_loop():
    """Dinleyici gelen her mesajı sıraya koyar, ayrı bir iş parçacığı sırayla işler. Kick'e yapılan silme/ban istekleri
    yavaşlasa da dinleyici sunucunun ping'lerine cevap vermeye devam eder (25 sn cevapsız kalırsa Kick bağlantıyı keser).
    Hiçbir mesaj atlanmaz; iş birikirse sırada bekler. Mesaj sıraya girmeden kaydedilir: kurallar başka bir mesaj için
    Kick'i beklerken de chat penceresinde hemen görünür."""
    from . import listener, moderation
    work = queue.Queue()
    threading.Thread(target=_worker, args=(work,), daemon=True).start()
    for slug, m in listener.messages(rooms):
        if "_event" not in m:
            CURRENT.set(slug)
            if channel() is None:  # kanal az önce listeden kaldırıldı
                continue
            m = moderation.from_websocket(m, channel()["broadcaster_user_id"])
            if not moderation.store(m):  # aynı mesaj ikinci kez geldi
                continue
        work.put((slug, m))


BACKLOG = 200  # sırada bu kadar mesaj birikince panelde uyarı


def _worker(work):
    from . import dikkat, moderation
    warned = False
    while True:
        slug, m = work.get()
        CURRENT.set(slug)
        if work.qsize() >= BACKLOG and not warned:
            print(f"[sıra] {work.qsize()} mesaj işlenmeyi bekliyor", flush=True)
            STATE["error"] = f"{time.strftime('%H:%M')} yoğunluk: {work.qsize()} mesaj sırada, sırayla işleniyor"
        warned = work.qsize() >= BACKLOG
        try:
            if channel() is None:  # kanal az önce listeden kaldırıldı
                continue
            if "_event" in m:
                moderation.mod_event(m)
            else:
                moderation.handle(m, stored=True)
        except Exception as e:  # tek bir mesajdaki hata botu düşürmesin
            STATE["error"] = f"{time.strftime('%H:%M')} aksiyon: {e}"
            traceback.print_exc()
        if "_event" not in m and channel() is not None:
            try:  # deneysel Dikkat: hatası moderasyonu etkilemesin
                dikkat.feed(slug, m)
            except Exception:
                traceback.print_exc()


def main():
    cmd = next((a for a in sys.argv[1:] if not a.startswith("--")), "run")  # otomatik başlatma yalnızca --no-browser ile çağırır
    CURRENT.set(selected())
    if cmd == "log":  # panelde seçili kanalın kayıtları
        for v in db.violations(50)[::-1]:
            print(time.strftime("%d.%m %H:%M", time.localtime(v["at"])), v["username"], v["rule"], f"#{v['count']}",
                  v["action"], v["detail"], [f"{m['username']}: {m['content']}" for m in json.loads(v["evidence"])], sep=" | ")
    elif cmd == "listen":  # yalnızca okuma testi: gelen mesajları ekrana yazar
        from . import listener
        for slug, m in listener.messages(rooms):
            print(slug, m["sender"]["username"], [b["type"] for b in m["sender"]["identity"]["badges"]], m["content"], flush=True)
    elif cmd == "run":
        from . import announcer, archive, autostart, moderation, panel, update
        url = f"http://localhost:{panel.PORT}"
        waits = 20 if "--restarted" in sys.argv else 0  # güncellemeden sonra eski süreç kapanana kadar bekle
        while True:
            try:
                server = panel.server()
                break
            except OSError:  # zaten çalışıyor: ikinci kez açan kullanıcıya paneli göster (otomatik başlatmada değil)
                if waits:
                    waits -= 1
                    time.sleep(0.5)
                    continue
                if "--no-browser" not in sys.argv:
                    open_panel(url)
                return
        if getattr(sys, "frozen", False):  # paketlenmiş uygulamada terminal yok; çıktılar dosyaya gider
            sys.stdout = sys.stderr = open(DATA / "bot.log", "a", encoding="utf-8", buffering=1)
        for slug in slugs():  # kurulumu biten kanallar açılışta kendiliğinden başlar
            CURRENT.set(slug)
            STATE["running"] = slug in ROOT["running"] and bool(channel()["chatroom_id"])
            STATE["announce"] = archive.announce_mode(slug)
        CURRENT.set(selected())
        moderation.resume_scans()
        threading.Thread(target=announcer.run, daemon=True).start()
        threading.Thread(target=chat_loop, daemon=True).start()
        update.cleanup()
        threading.Thread(target=update.watch, daemon=True).start()
        try:
            autostart.refresh()
        except OSError as e:
            print(f"[otomatik başlatma] yenilenemedi: {e}", flush=True)
        print(f"Bot çalışıyor ({VERSION}). Panel: {url}", flush=True)
        if "--no-browser" not in sys.argv:
            open_panel(url)
        server.serve_forever()
    else:
        sys.exit(__doc__)


if __name__ == "__main__":  # python -m bot; derlenmiş uygulama run.py üzerinden çağırır
    main()
