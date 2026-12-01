"""kick-bot [run | log | listen]"""
import json, os, sys, threading, time, traceback, webbrowser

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
    from . import listener, moderation
    for slug, m in listener.messages(rooms):
        CURRENT.set(slug)
        try:
            if channel() is None:  # kanal az önce listeden kaldırıldı
                continue
            if "_event" in m:
                moderation.mod_event(m)
            else:
                moderation.handle(moderation.from_websocket(m, channel()["broadcaster_user_id"]))
        except Exception as e:  # tek bir mesajdaki hata botu düşürmesin
            STATE["error"] = f"{time.strftime('%H:%M')} aksiyon: {e}"
            traceback.print_exc()


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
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
        from . import announcer, panel
        url = f"http://localhost:{panel.PORT}"
        try:
            server = panel.server()
        except OSError:  # zaten çalışıyor: ikinci kez açan kullanıcıya paneli göster
            open_panel(url)
            return
        if getattr(sys, "frozen", False):  # paketlenmiş uygulamada terminal yok; çıktılar dosyaya gider
            sys.stdout = sys.stderr = open(DATA / "bot.log", "a", encoding="utf-8", buffering=1)
        for slug in slugs():  # kurulumu biten kanallar açılışta kendiliğinden başlar
            CURRENT.set(slug)
            STATE["running"] = slug in ROOT["running"] and bool(channel()["chatroom_id"])
        CURRENT.set(selected())
        threading.Thread(target=announcer.run, daemon=True).start()
        threading.Thread(target=chat_loop, daemon=True).start()
        print(f"Bot çalışıyor ({VERSION}). Panel: {url}", flush=True)
        if "--no-browser" not in sys.argv:
            open_panel(url)
        server.serve_forever()
    else:
        sys.exit(__doc__)


main()
