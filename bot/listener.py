"""Kick chat'ini sitenin kendi websocket'inden okur. Resmi değil: Kick değiştirirse burası bozulur."""
import json, time, urllib.request, uuid

from websockets.sync.client import connect

from . import CURRENT, SSL, STATE

AUTH = "https://web.kick.com/api/v1/realtime/auth/connection"
# shortcut: adres sabit yazıldı; Kick bölgeyi değiştirirse web.kick.com/api/v1/realtime/connection cevabından okunmalı
WS = "wss://realtime.us-east-1.platform.kick.com/connection/websocket"
REFRESH = 30 * 60  # misafir token'ı 45 dk geçerli


def _token(client_id):
    req = urllib.request.Request(AUTH, json.dumps({"client_id": client_id}).encode(),
                                 {"Content-Type": "application/json", "User-Agent": "kick-bot"})
    with urllib.request.urlopen(req, timeout=15, context=SSL) as r:
        return json.load(r)["data"]["token"]


def chat_message(frame):
    """Sunucudan gelen tek satır bir chat mesajıysa mesaj sözlüğünü, değilse None döndürür."""
    data = (frame.get("push") or {}).get("pub", {}).get("data") or {}
    return json.loads(data["data"]) if data.get("event") == "App\\Events\\ChatMessageEvent" else None


MOD_EVENTS = {"App\\Events\\MessageDeletedEvent": "deleted", "App\\Events\\UserBannedEvent": "banned",
              "RewardRedeemedEvent": "reward"}  # sadakat puanı ödülü: chatroom_<id> odasından gelir


def mod_event(frame):
    """Başka bir moderatörün silme/ban/timeout olayıysa {"_event": "deleted"|"banned", ...olay alanları}, değilse None."""
    data = (frame.get("push") or {}).get("pub", {}).get("data") or {}
    kind = MOD_EVENTS.get(data.get("event"))
    return {"_event": kind, **json.loads(data["data"])} if kind else None


def _mark(rooms, **state):
    """rooms'taki her kanalın durumunu günceller."""
    for slug in rooms.values():
        CURRENT.set(slug)
        STATE.update(state)


def _room_of(frame, rooms):
    """Mesajın geldiği oda: push'taki 'chatrooms.<id>.v2' ya da 'chatroom_<id>' adından; ad yoksa tek oda dinleniyorsa o."""
    name = (frame.get("push") or {}).get("channel") or ""
    room = int(name.split(".")[1]) if name.startswith("chatrooms.") else int(name[9:]) if name[9:].isdigit() and name.startswith("chatroom_") else None
    return rooms.get(room) or (next(iter(rooms.values())) if len(rooms) == 1 else None)


def messages(get_rooms):
    """Sonsuz üreteç: get_rooms()'un verdiği bütün odaları ({chatroom_id: kanal}) tek bağlantıdan dinler, (kanal, mesaj) verir.
    Bağlantı koparsa 5 sn sonra, oda listesi değişirse hemen yeniden bağlanır. Oda yoksa bekler."""
    client_id = str(uuid.uuid4())
    while True:
        rooms = {}
        try:
            rooms = get_rooms()
            if not rooms:
                time.sleep(1)
                continue
            with connect(WS, ssl=SSL) as ws:
                ws.send(json.dumps({"connect": {"token": _token(client_id), "name": "js"}, "id": 1}))
                for i, room in enumerate(rooms, 2):
                    ws.send(json.dumps({"subscribe": {"channel": f"chatrooms.{room}.v2", "flag": 1}, "id": i}))
                for i, room in enumerate(rooms, 2 + len(rooms)):  # sadakat ödülleri ayrı odadan gelir
                    ws.send(json.dumps({"subscribe": {"channel": f"chatroom_{room}", "flag": 1}, "id": i}))
                renew, lost = time.time() + REFRESH, False
                while get_rooms() == rooms:
                    try:
                        data = ws.recv(timeout=5)
                    except TimeoutError:
                        continue
                    for line in data.splitlines():
                        frame = json.loads(line)
                        if frame == {}:  # sunucunun ping'i; cevap gelmezse bağlantıyı kapatır
                            ws.send("{}")
                        elif "error" in frame and frame.get("id", 0) >= 2 + len(rooms):  # ödül odası reddedildi: chat yine çalışır
                            print("[chat] sadakat ödülü odasına bağlanılamadı:", list(rooms.values())[frame["id"] - 2 - len(rooms)], frame["error"], flush=True)
                        elif "error" in frame and frame.get("id", 0) >= 2:  # tek bir odanın aboneliği reddedildi: diğerleri sürsün
                            slug = list(rooms.values())[frame["id"] - 2]
                            _mark({0: slug}, chat=False, error=f"{time.strftime('%H:%M')} chat odasına bağlanılamadı: {frame['error']}")
                        elif "error" in frame:
                            raise RuntimeError(frame["error"])
                        elif "subscribe" in frame:  # abonelik onayı
                            if frame["id"] - 2 < len(rooms):
                                _mark({0: list(rooms.values())[frame["id"] - 2]}, chat=True)
                        elif (slug := _room_of(frame, rooms)) is None:
                            if "push" in frame and not lost:  # Kick biçimi değiştirdiyse sessizce kaybolmasın
                                lost = True
                                print("[chat] hangi kanala ait olduğu anlaşılamayan mesaj:", line[:300], flush=True)
                                _mark(rooms, error=f"{time.strftime('%H:%M')} chat: mesajlar kanala ayrılamıyor (Kick biçimi değişmiş olabilir)")
                            continue
                        elif (msg := chat_message(frame)) is not None:
                            yield slug, msg
                        elif (ev := mod_event(frame)) is not None:
                            yield slug, ev
                    if time.time() > renew:
                        ws.send(json.dumps({"refresh": {"token": _token(client_id)}, "id": 1}))
                        renew = time.time() + REFRESH
            _mark(rooms, chat=False)
        except Exception as e:
            _mark(rooms, chat=False, error=f"{time.strftime('%H:%M')} chat bağlantısı: {e}")
            print("websocket koptu, yeniden bağlanılıyor:", e, flush=True)
            time.sleep(5)
