"""Kick API: OAuth girişi, token yenileme ve botun kullandığı uç noktalar."""
import base64, copy, hashlib, http.server, json, os, re, secrets, shutil, subprocess, sys, threading, time, tomllib
import urllib.error, urllib.parse, urllib.request

from . import CFG, CURRENT, DATA, SSL, channel, current, db, save, selected

AUTH = "https://id.kick.com/oauth"
API = "https://api.kick.com/public/v1"
REDIRECT = "http://localhost:8080/callback"
SCOPES = "user:read channel:read chat:write moderation:ban moderation:chat_message:manage"
TOKENS = DATA / "tokens.json"
SECRETS = DATA / "secrets.json"  # panelden girilen Kick uygulama anahtarı
SESSION = DATA / "session.txt"  # kick.com oturum token'ı: sahip olunan (abonelik) emoteleri için
_lock = threading.Lock()
_login = {}  # süren girişin state ve verifier değerleri


def _private(path, text):
    path.touch(mode=0o600)  # hesabın anahtarı, yalnızca sahibi okusun
    path.write_text(text)


def _app():
    if SECRETS.exists():
        return json.loads(SECRETS.read_text())
    return tomllib.loads((DATA / "secrets.toml").read_text(encoding="utf-8"))  # eski kurulum


def has_app():
    return SECRETS.exists() or (DATA / "secrets.toml").exists()


def _http(method, url, *, form=None, body=None, token=None, agent="kick-bot", extra=None):
    headers, data = {"User-Agent": agent, **(extra or {})}, None
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, headers, method=method), timeout=20, context=SSL) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{method} {url} -> {e.code} {e.read()[:300]!r}") from None
    return json.loads(raw) if raw else None


def _token_request(**form):
    tok = _http("POST", AUTH + "/token", form={
        "client_id": _app()["client_id"], "client_secret": _app()["client_secret"], **form})
    tok["expires_at"] = time.time() + int(tok["expires_in"]) - 60
    _private(TOKENS, json.dumps(tok))
    return tok


def _adopt_account():
    """Girişten sonra nick'i ve kendi kanalını ayara ekler; kullanıcı bunları elle yazmak zorunda kalmaz."""
    CURRENT.set(selected())  # giriş dönüşü ayrı bir iş parçacığında gelir; panelde düzenlenen kanalın ayarıyla kaydedilir
    cfg = copy.deepcopy(dict(CFG))
    me, own = api("GET", "/users")["data"][0], api("GET", "/channels")["data"]
    cfg["nick"] = cfg["nick"] or me["name"]
    for ch in own:
        if ch["slug"].lower() not in [c["slug"].lower() for c in cfg["channels"]]:
            cfg["channels"].append({"slug": ch["slug"], "chatroom_id": 0, "broadcaster_user_id": ch["broadcaster_user_id"]})
        cfg["channel"] = cfg["channel"] or ch["slug"]
    save(cfg)


class _Callback(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        got = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query))
        try:
            if not _login or got.get("state") != _login["state"] or "code" not in got:
                raise RuntimeError(f"Kick girişi onaylamadı: {got.get('error_description') or got.get('error') or 'geçersiz istek'}")
            _token_request(grant_type="authorization_code", redirect_uri=REDIRECT,
                           code_verifier=_login.pop("verifier"), code=got["code"])
            _login.clear()
            _adopt_account()
            self.send_response(302)
            self.send_header("Location", _login_done)
            self.end_headers()
        except Exception as e:
            self.send_response(400)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            hint = ("İnternet bağlantını kontrol edip panelden yeniden dene." if isinstance(e, OSError)
                    else "Client ID ve Client Secret değerlerini kontrol edip panelden yeniden dene.")
            self.wfile.write(f"Giriş başarısız: {e}\n\n{hint}".encode())

    def log_message(self, *a):
        pass


_login_done = "http://localhost:8765/"
_server = None


def login_start(client_id=None, client_secret=None, done_url=None):
    """Girişi başlatır ve tarayıcıda açılacak Kick adresini döndürür. Kick, onaydan sonra REDIRECT'e döner."""
    global _server, _login_done
    if client_id and client_secret:
        _private(SECRETS, json.dumps({"client_id": client_id.strip(), "client_secret": client_secret.strip()}))
    if not has_app():
        raise ValueError("Client ID ve Client Secret gerekli")
    _login_done = done_url or _login_done
    with _lock:
        if _server is None:
            _server = http.server.ThreadingHTTPServer(("127.0.0.1", 8080), _Callback)
            threading.Thread(target=_server.serve_forever, daemon=True).start()
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    _login.update(state=secrets.token_urlsafe(16), verifier=verifier)
    return AUTH + "/authorize?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": _app()["client_id"], "redirect_uri": REDIRECT, "state": _login["state"],
        "scope": SCOPES, "code_challenge": challenge, "code_challenge_method": "S256"})


def _token():
    with _lock:
        tok = json.loads(TOKENS.read_text())
        if time.time() > tok["expires_at"]:
            tok = _token_request(grant_type="refresh_token", refresh_token=tok["refresh_token"])
        return tok["access_token"]


def api(method, path, body=None, **query):
    url = API + path + ("?" + urllib.parse.urlencode(query, doseq=True) if query else "")
    return _http(method, url, body=body, token=_token())


def _bid():
    if channel() is None:
        raise ValueError("Önce bir kanal ekle")
    return channel()["broadcaster_user_id"]


def logged_in():
    return TOKENS.exists()


def resolve(slug):
    """Kanal adından resmi API'deki yayıncı numarasını bulur."""
    data = api("GET", "/channels", slug=slug)["data"]
    if not data:
        raise ValueError(f"'{slug}' adında bir kanal bulunamadı")
    return data[0]["broadcaster_user_id"]


def _dry(what):
    """dry_run açıksa aksiyonu yalnızca ekrana yazar."""
    if CFG["dry_run"]:
        print("  [aksiyon]", what, flush=True)
    return CFG["dry_run"]


def send(text, reply_to=None):
    if _dry(f"chate mesaj yazılır: {text}"):
        return
    body = {"broadcaster_user_id": _bid(), "content": with_emotes(text, _emote_table())[:500], "type": "user"}
    if reply_to:
        body["reply_to_message_id"] = reply_to
    api("POST", "/chat", body)


MINE = set()  # (kanal, "msg"|"user", id): botun kendi sildiği mesajlar ve banladığı kullanıcılar; dinleyici bunları başkasının işi sanmasın


def delete(message_id):
    if _dry(f"mesaj silinir (id {message_id})"):
        return
    MINE.add((current(), "msg", str(message_id)))
    api("DELETE", "/chat/" + urllib.parse.quote(message_id, safe=""))
    db.mark_deleted(str(message_id))


def timeout(user_id, minutes, reason):
    if _dry(f"{minutes} dk timeout atılır (kullanıcı {user_id}, sebep: {reason})"):
        return
    MINE.add((current(), "user", user_id))
    api("POST", "/moderation/bans", {
        "broadcaster_user_id": _bid(), "user_id": user_id, "duration": minutes, "reason": reason[:100]})
    db.set_status(user_id, "timeout", time.time() + minutes * 60)


def ban(user_id, reason):
    if _dry(f"kalıcı ban atılır (kullanıcı {user_id}, sebep: {reason})"):
        return
    MINE.add((current(), "user", user_id))
    api("POST", "/moderation/bans", {"broadcaster_user_id": _bid(), "user_id": user_id, "reason": reason[:100]})
    db.set_status(user_id, "ban")


def unban(user_id):
    if _dry(f"timeout/ban kaldırılır (kullanıcı {user_id})"):
        return
    api("DELETE", "/moderation/bans", {"broadcaster_user_id": _bid(), "user_id": user_id})
    db.set_status(user_id, "open")


def is_live():
    if CFG["dry_run"] and not logged_in():  # girişsiz denemede yayın açık sayılır
        return True
    data = api("GET", "/channels", broadcaster_user_id=_bid())["data"]
    return bool(data and (data[0].get("stream") or {}).get("is_live"))


LOGIN = {"state": "idle", "error": ""}  # "Kick'e bağlan" düğmesinin durumu: idle | waiting | done | error
PROFILE = DATA / "kick-oturum"  # bağlanma penceresinin kendi tarayıcı profili: giriş hatırlanır, normal tarayıcıya dokunulmaz


def _browser():
    """Yüklü Chrome, Edge ya da Brave; yoksa None."""
    for name in ("google-chrome", "google-chrome-stable", "brave", "brave-browser", "microsoft-edge", "microsoft-edge-stable", "chromium", "chromium-browser"):
        if path := shutil.which(name):
            return path
    for base in filter(None, (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"), os.environ.get("LOCALAPPDATA"))):
        for rel in (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe", r"BraveSoftware\Brave-Browser\Application\brave.exe"):
            if os.path.exists(path := os.path.join(base, rel)):
                return path
    return None


def _session_cookie(port_file):
    """Açık bağlanma penceresinden kick.com oturum çerezi; henüz giriş yapılmadıysa None."""
    from websockets.sync.client import connect
    port, path = port_file.read_text().split("\n")[:2]
    with connect(f"ws://127.0.0.1:{port.strip()}{path.strip()}", max_size=None) as ws:
        ws.send(json.dumps({"id": 1, "method": "Storage.getCookies"}))
        while (r := json.loads(ws.recv())).get("id") != 1:
            pass
        found = next((c["value"] for c in r["result"]["cookies"] if c["name"] == "session_token" and c["domain"].endswith("kick.com")), None)
        if found:
            ws.send(json.dumps({"id": 2, "method": "Browser.close"}))
        return found


def login_session():
    """Ayrı bir tarayıcı penceresinde kick.com'u açar; kullanıcı giriş yapınca oturumu kaydeder ve pencereyi kapatır.
    Profil saklandığı için sonraki seferlerde giriş hatırlanır, pencere kendiliğinden kapanır."""
    exe = _browser()
    if not exe:
        raise ValueError("Chrome, Edge ya da Brave bulunamadı")
    if LOGIN["state"] == "waiting":
        raise ValueError("Bağlanma penceresi zaten açık")
    port_file = PROFILE / "DevToolsActivePort"
    port_file.unlink(missing_ok=True)
    env = dict(os.environ)
    if getattr(sys, "frozen", False) and "LD_LIBRARY_PATH" in env:  # paketlenmiş uygulamanın kütüphaneleri tarayıcıyı bozmasın
        env["LD_LIBRARY_PATH"] = env.get("LD_LIBRARY_PATH_ORIG", "")
    # Hata ayıklama portu yalnızca bu bilgisayardan, yalnızca pencere açıkken ve yalnızca bu ayrı profilde açılır.
    proc = subprocess.Popen([exe, f"--user-data-dir={PROFILE}", "--remote-debugging-port=0", "--remote-debugging-address=127.0.0.1",
                             "--no-first-run", "--no-default-browser-check", "--new-window", "https://kick.com/"],
                            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    LOGIN.update(state="waiting", error="")

    def wait():
        end = time.time() + 15 * 60
        try:
            while time.time() < end:
                time.sleep(2)
                if proc.poll() is not None:
                    raise ValueError("Pencere giriş yapılmadan kapatıldı")
                if port_file.exists() and (token := _session_cookie(port_file)):
                    set_session(token)
                    return LOGIN.update(state="done")
            proc.terminate()
            raise ValueError("15 dakika içinde giriş yapılmadı")
        except Exception as e:
            LOGIN.update(state="error", error=str(e)[:200])
    threading.Thread(target=wait, daemon=True).start()


def set_session(token):
    """Boş verilirse siler. Çerezdeki hali (%7C) de kabul edilir."""
    token = urllib.parse.unquote(token.strip())
    if token:
        _private(SESSION, token)
    else:
        SESSION.unlink(missing_ok=True)


def emotes():
    """Kanalda kullanılabilen emoteler, isim -> id: kanalın, global, emoji ve (oturum varsa) sahip olunanlar."""
    return {e["name"]: e["id"] for g in emote_groups() for e in g["emotes"]}


_emote_cache = {}  # kanal -> [son çekilme zamanı, tablo]; her kanalın kendi emoteleri var


def _emote_table():
    """Gönderilen her mesajda emote listesi çekilmesin: 5 dakikada bir yenilenir. Çekilemezse eldeki liste kullanılır."""
    cache = _emote_cache.setdefault(current(), [0.0, {}])
    if time.time() - cache[0] > 300:
        try:
            cache[:] = [time.time(), emotes()]
        except Exception as e:
            cache[0] = time.time() - 240  # 1 dk sonra tekrar dene
            print("[emote] liste alınamadı:", e, flush=True)
    return cache[1]


def emote_groups():
    """Panelin emote seçicisi için gruplar: [{name, emotes: [{id, name}]}]."""
    session = SESSION.read_text().strip() if SESSION.exists() else None
    # shortcut: kick.com'un resmi olmayan uç noktası; resmi API emote listesi verirse ona geçilmeli
    groups = _http("GET", "https://kick.com/emotes/" + urllib.parse.quote(_slug()), token=session, agent="Mozilla/5.0")
    return [{"name": g.get("name") or g.get("slug") or "Kanal",
             "emotes": [{"id": e["id"], "name": e["name"]} for e in g["emotes"]]} for g in groups]


WEB = "https://web.kick.com/api/v1"
_WEB_HEADERS = {"Origin": "https://kick.com", "x-app-platform": "web", "Accept": "application/json"}


def clip(seconds, title):
    """Bağlamdaki kanalın canlı yayınından senin hesabınla clip alır, linkini döndürür; yayın kapalıysa None.
    Kick'in kendi /clip komutunun yaptığı gibi: son 'seconds' saniye. Başlık boşsa yayın başlığı (50 karakter)."""
    # shortcut: kick.com sitesinin resmi olmayan uç noktaları (sitenin /clip komutuyla aynı); Kick değiştirirse bozulur
    session = SESSION.read_text().strip() if SESSION.exists() else ""
    if not session:
        raise ValueError("Clip için Kick'e bağlı olmak gerekli (panel: Duyurular > Kick'e bağlan)")
    live = (_http("GET", f"{WEB}/channels/{urllib.parse.quote(_slug())}/livestream", agent="Mozilla/5.0", extra=_WEB_HEADERS) or {}).get("data") or {}
    stream = live.get("livestream") or {}
    if not stream.get("id"):
        return None
    title = (title or stream.get("title") or "")[:50]
    if _dry(f"{seconds} sn clip alınır: {title!r}"):
        return f"https://kick.com/{_slug()}/clips/(yazdırma modu, clip alınmadı)"
    made = _http("POST", f"{WEB}/clips", body={"video_id": stream["id"]}, token=session, agent="Mozilla/5.0", extra=_WEB_HEADERS)["data"]
    done = _http("POST", f"{WEB}/clips/{urllib.parse.quote(made['id'])}/finalize", token=session, agent="Mozilla/5.0", extra=_WEB_HEADERS,
                 body={"title": title, "trim_duration": seconds, "trim_start": max(0, (made.get("source_duration") or seconds) - seconds)})["data"]
    return f"https://kick.com/{_slug()}/clips/{done.get('id') or made['id']}"


_badge_cache = {}  # kanal -> (zaman, rozetler)


def subscriber_badges():
    """Kanalın abone rozetleri [{months, src}], aya göre artan; kanal tanımlamadıysa boş. Saatte bir yenilenir."""
    got = _badge_cache.get(current())
    if got and time.time() - got[0] < 3600:
        return got[1]
    # shortcut: kick.com'un resmi olmayan uç noktası (emote listesiyle aynı); bozulursa rozetler sayıyla gösterilir
    data = _http("GET", "https://kick.com/api/v2/channels/" + urllib.parse.quote(_slug()), agent="Mozilla/5.0")
    badges = sorted(({"months": b["months"], "src": b["badge_image"]["src"]} for b in data.get("subscriber_badges") or []
                     if str((b.get("badge_image") or {}).get("src", "")).startswith("https://")), key=lambda b: b["months"])
    _badge_cache[current()] = (time.time(), badges)
    return badges


def _slug():
    if channel() is None:
        raise ValueError("Önce bir kanal ekle")
    return channel()["slug"]


def with_emotes(text, table):
    """Metindeki emote isimlerini chat biçimine ([emote:id:isim]) çevirir; zaten çevrilmiş olanlara dokunmaz."""
    return re.sub(r"\[emote:[^\]]*\]|[^\s\[\]]+",
                  lambda m: f"[emote:{table[m[0]]}:{m[0]}]" if m[0] in table else m[0], text)
