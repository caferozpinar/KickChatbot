"""Ortak durum: ayarlar (config.json), doğrulama ve botun anlık durumu."""
import collections.abc, contextvars, copy, json, os, re, shutil, ssl, sys, threading
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def _data_dir():
    """Ayarların, giriş bilgisinin ve veritabanının durduğu klasör."""
    if os.environ.get("KICK_BOT_DATA"):
        d = Path(os.environ["KICK_BOT_DATA"])
    elif not getattr(sys, "frozen", False) and (REPO / "config.json").exists():
        return REPO  # kaynak koddan çalışan, ayarı kodun yanında duran kurulum
    else:  # Windows: %APPDATA%\kick-bot, Linux: ~/.local/share/kick-bot
        d = Path(os.environ.get("APPDATA") or os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "kick-bot"
    d.mkdir(parents=True, exist_ok=True)
    return d


# Windows'un kendi sertifika deposu eksik olabiliyor (yeni kurulumlar, Wine); certifi'nin listesi de eklenir.
SSL = ssl.create_default_context()
try:
    import certifi
    SSL.load_verify_locations(certifi.where())
except ImportError:
    pass

DATA = _data_dir()
CONFIG = DATA / "config.json"
_V = Path(__file__).with_name("VERSION")
VERSION = _V.read_text().strip() if _V.exists() else "geliştirme"  # derlemede release.yml etiketi yazar

# Yeni kurulumun ayarı: güvenli taraf (yazdırma modu açık, model kapalı, liste boş).
DEFAULT = {
    "dry_run": True, "nick": "", "exempt_badges": ["broadcaster", "moderator", "vip"], "exempt_names": [], "reset_seconds": 60, "cross_ban": False, "watch": False,  # watch: moderatör olmadığın kanal, yalnızca izlenir ve kaydedilir
    "channel": "", "channels": [], "running": [],
    "blacklist": {"enabled": True, "mod_strikes": True, "strikes_before_timeout": 3, "timeout_minutes": 10, "words": [], "allowed": [], "decay_minutes": 30},
    "caps": {"enabled": True, "streak": 5, "min_letters": 4, "timeout_minutes": 5, "warning": "lütfen büyük harfle yazma."},
    "llm": {"enabled": False, "url": "http://localhost:11434", "model": "gemma4:e2b", "context_messages": 5,
            "dry_run": True, "examples": ""},
    "announcements": {"enabled": True, "gap_minutes": 5, "repeat_min_minutes": 20, "repeat_max_minutes": 40, "messages": [],
                      "adaptive": False, "busy_gap_minutes": 2, "busy_per_minute": 20},  # adaptive: chat yoğunlaştıkça aralık gap'ten busy_gap'e iner
    "spam": {"enabled": False, "similarity_percent": 80, "repeat_count": 3, "min_words": 3, "timeout_minutes": 5, "window_minutes": 5,
             "warning": "lütfen aynı mesajı tekrar tekrar yazma, spam yapma."},
    "commands": {"enabled": True, "cooldown_seconds": 10, "items": []},
    "bots": {"enabled": False, "similarity_percent": 80, "max_messages": 3, "history_check": False, "network": False, "auto_cross": False,
             "welcome_enabled": False, "welcome_sender": "", "welcome_text": "", "templates": [], "groups": [],
             "follow_check": False, "follow_max_level": 3},  # şüpheli hesap: düşük seviyeli
    "helpers": {"enabled": True, "nicks": [], "commands": [{"trigger": "!sil", "do": "delete", "minutes": 0}, {"trigger": "!to", "do": "timeout", "minutes": 5}]},
    "rewards": {"enabled": True, "items": []},  # sadakat puanı ödülleri: ödül adı -> kime kaç dk timeout, chate ne yazılır
    "dikkat": {"enabled": False, "budget": 1, "risk": 50},  # deneysel Dikkat akışı; budget: 5 dakikada en fazla kaç riskli mesaj; risk: eşik yüzdesi
}

# Ayar dosyasının biçimi. Listelerdeki tek eleman, liste elemanlarının şablonudur.
SHAPE = {
    "dry_run": True, "nick": "", "exempt_badges": [""], "exempt_names": [""], "reset_seconds": 1, "cross_ban": False, "watch": False,
    "channel": "",
    "channels": [{"slug": "", "chatroom_id": 1, "broadcaster_user_id": 1}], "running": [""],
    "blacklist": {"enabled": True, "mod_strikes": True, "strikes_before_timeout": 1, "timeout_minutes": 1, "words": [{"word": "", "match": "", "targeted": False, "action": "", "minutes": 1, "notify": False}], "allowed": [""], "decay_minutes": 1},
    "caps": {"enabled": True, "streak": 1, "min_letters": 1, "timeout_minutes": 1, "warning": ""},
    "llm": {"enabled": False, "url": "", "model": "", "context_messages": 1,
            "dry_run": True, "examples": ""},
    "announcements": {"enabled": True, "gap_minutes": 1, "repeat_min_minutes": 1, "repeat_max_minutes": 1, "messages": [{"text": "", "active": True, "more": [""]}],  # more: arkasından atılan devam mesajları
                      "adaptive": False, "busy_gap_minutes": 1, "busy_per_minute": 1},
    "spam": {"enabled": False, "similarity_percent": 1, "repeat_count": 1, "min_words": 1, "timeout_minutes": 1, "window_minutes": 1, "warning": ""},
    "commands": {"enabled": True, "cooldown_seconds": 1, "items": [{"trigger": "", "response": ""}]},
    "bots": {"enabled": False, "similarity_percent": 1, "max_messages": 1, "history_check": False, "network": False, "auto_cross": False, "welcome_enabled": False, "welcome_sender": "", "welcome_text": "", "templates": [{"text": "", "active": True}], "groups": [{"text": "", "active": True}],
             "follow_check": False, "follow_max_level": 1},
    "helpers": {"enabled": True, "nicks": [""], "commands": [{"trigger": "", "do": "", "minutes": 1}]},
    "rewards": {"enabled": True, "items": [{"title": "", "target": "", "minutes": 1, "message": "", "protect": True}]},
    "dikkat": {"enabled": False, "budget": 1, "risk": 50},
}
_CHOICES = {"match": ("exact", "variants", "anywhere", "sensitive", "group"),  # birebir / türevleriyle / her yerde / hassas / grup
            "action": ("standard", "delete", "timeout", "ban", "dikkat"),
            "do": ("delete", "timeout", "ban"),
            "target": ("self", "input")}  # ödülün cezası: kullanan kişiye / ödüle yazılan kişiye  # geçici moderatör komutunun işlemi   # standart / yalnızca sil / doğrudan timeout / doğrudan ban
_LIMITS = {"examples": 20000, "text": 500, "url": 200, "response": 450, "warning": 450, "trigger": 30, "message": 450, "more": 500}  # metin uzunluk sınırları (varsayılan 100)


def _check(value, ref, path, key=""):
    if isinstance(ref, dict):
        if not isinstance(value, dict) or set(value) != set(ref):
            raise ValueError(f"{path}: alanlar eksik ya da fazla")
        return {k: _check(value[k], ref[k], f"{path}.{k}", k) for k in ref}
    if isinstance(ref, list):
        if not isinstance(value, list) or len(value) > 2000:
            raise ValueError(f"{path}: liste olmalı")
        return [_check(v, ref[0], f"{path}[{i}]", key) for i, v in enumerate(value)]
    if type(value) is not type(ref):
        raise ValueError(f"{path}: türü yanlış")
    if isinstance(ref, str):
        value = value.strip()
        if key in _CHOICES and value not in _CHOICES[key]:
            raise ValueError(f"{path}: geçersiz seçenek")
        if len(value) > _LIMITS.get(key, 100) or (not value and key not in ("examples", "nick", "channel", "warning", "welcome_sender", "welcome_text", "message")):  # nick ve kanal kurulumda dolar
            raise ValueError(f"{path}: boş ya da çok uzun")
        if key == "trigger" and " " in value:
            raise ValueError(f"{path}: komut tek kelime olmalı (ör. !abone)")
        if key == "slug" and not re.fullmatch(r"[A-Za-z0-9_-]{1,25}", value):  # dosya adında kullanılıyor
            raise ValueError(f"{path}: kanal adı yalnızca harf, rakam, _ ve - içerebilir")
    elif isinstance(ref, int) and not isinstance(ref, bool):
        # chatroom_id 0: henüz bağlanmadı. Kelimenin minutes değeri 0: genel timeout süresi kullanılır.
        if value < (0 if key in ("chatroom_id", "minutes", "max_messages") else 1) or ("minutes" in key and value > 10080):
            raise ValueError(f"{path}: 1 ile {10080 if key.endswith('_minutes') else 'sonsuz'} arasında olmalı")
    return value


def validate(cfg):
    """Biçimi ve sınırları denetler; temizlenmiş ayarı döndürür, sorun varsa ValueError."""
    cfg = _check(cfg, SHAPE, "ayar")
    slugs = [c["slug"].lower() for c in cfg["channels"]]
    twice = next((s for s in slugs if slugs.count(s) > 1), None)
    if twice:
        raise ValueError(f"'{twice}' kanalı listede iki kez var; birini kaldır")
    if (slugs or cfg["channel"]) and cfg["channel"].lower() not in slugs:
        raise ValueError(f"Seçili kanal ('{cfg['channel']}') kanal listesinde yok")
    cfg["running"] = [s for s in dict.fromkeys(r.lower() for r in cfg["running"]) if s in slugs]  # kaldırılan kanal düşer
    a = cfg["announcements"]
    if a["adaptive"] and a["busy_gap_minutes"] > a["gap_minutes"]:
        raise ValueError("Duyuru: yoğun chatteki aralık, normal aralıktan uzun olamaz")
    if a["repeat_min_minutes"] > a["repeat_max_minutes"]:
        raise ValueError("Duyuru tekrar süresinde en az, en çoktan büyük olamaz")
    if cfg["spam"]["similarity_percent"] > 100:
        raise ValueError("Spam benzerlik yüzdesi 100'den büyük olamaz")
    if cfg["bots"]["welcome_enabled"] and ("{kullanıcı}" not in cfg["bots"]["welcome_text"] or not cfg["bots"]["welcome_sender"]):
        raise ValueError("Takip karşılaması: mesajı atan hesap dolu olmalı, mesajda {kullanıcı} geçmeli")
    if cfg["bots"]["similarity_percent"] > 100:
        raise ValueError("Bot kalıbı benzerlik yüzdesi 100'den büyük olamaz")
    if not 2 <= cfg["spam"]["repeat_count"] <= 50:
        raise ValueError("Spam tekrar sayısı 2 ile 50 arasında olmalı")
    if cfg["spam"]["window_minutes"] > 60:
        raise ValueError("Spam süresi en çok 60 dakika olabilir")
    if not 1 <= cfg["dikkat"]["budget"] <= 10:
        raise ValueError("Dikkat: 5 dakikada 1 ile 10 arası mesaj olabilir")
    if not 1 <= cfg["dikkat"]["risk"] <= 100:
        raise ValueError("Dikkat: risk eşiği yüzde 1 ile 100 arası olmalı")
    return cfg


def migrate(cfg):
    """Eski sürümün ayar dosyasını bugünkü biçime getirir: eksik bölümler varsayılanla dolar, kelimeler yeni alanları alır."""
    if "running" not in cfg:  # eski sürümde yalnızca seçili kanal çalışırdı
        cfg = {**cfg, "running": [cfg["channel"].lower()] if cfg.get("channel") else []}
    cfg = {**copy.deepcopy(DEFAULT), **{k: v for k, v in cfg.items() if k != "clip"}}  # v1.0.24-25'in kaldırılan clip ayarı
    cfg["caps"] = {**DEFAULT["caps"], **cfg["caps"]}  # eski dosyada "warning" yok
    cfg["spam"] = {**DEFAULT["spam"], **cfg["spam"]}  # eski dosyada "window_minutes" yok
    cfg["bots"] = {**DEFAULT["bots"], **{k: v for k, v in cfg["bots"].items() if k != "follow_min_days"}}  # eski dosyada "max_messages", "history_check", "welcome_*" yok; follow_min_days v1.0.50-52'de vardı
    cfg["announcements"]["messages"] = [{"more": [], **({"text": m, "active": True} if isinstance(m, str) else m)}  # eski sürümde düz metindi; "more" v1.0.70'te geldi
                                        for m in cfg["announcements"]["messages"]]
    cfg["blacklist"] = {**DEFAULT["blacklist"], **cfg["blacklist"]}  # eski dosyada "allowed", "enabled", "mod_strikes" yok
    for k in ("announcements", "commands", "helpers", "dikkat"):  # eski dosyada "enabled" yok; dikkat'te "risk" v1.0.72'de geldi
        cfg[k] = {**DEFAULT[k], **cfg[k]}
    cfg["blacklist"]["words"] = [
        {"word": w["word"], "match": w.get("match") or ("anywhere" if w.get("anywhere") else "variants"),
         "targeted": w.get("targeted", False), "action": w.get("action", "standard"), "minutes": w.get("minutes", 0), "notify": w.get("notify", False)}
        for w in cfg["blacklist"]["words"]]
    return cfg


GLOBAL = ("nick", "channel", "channels", "running")  # bütün kanallarda ortak; geri kalan her ayar kanala özel; running: açılışta başlayan kanallar
SETTINGS = tuple(k for k in DEFAULT if k not in GLOBAL)
# Bu iş parçacığının çalıştığı kanal (küçük harfli adı). Kanal ayarı, durumu ve veritabanı buna göre seçilir.
# Bilerek varsayılanı yok: bağlamı kurulmamış bir iş yanlış kanala ban atmasın, hata versin.
CURRENT = contextvars.ContextVar("channel")
ROOT = {"nick": "", "channel": "", "channels": [], "running": []}  # ortak ayarlar; channels öğelerinde kanal ayarı yok
_SETTINGS = {}  # kanal adı -> kanal ayarı; "" henüz kanal eklenmemiş kurulumun ayarı
_save_lock = threading.Lock()
_old_format = False  # ayar dosyası tek ayarlı eski biçimdeyse ilk kayıtta yedeği alınır


def current():
    try:
        return CURRENT.get()
    except LookupError:
        raise RuntimeError("Kanal bağlamı kurulmadan kanal ayarı okunamaz") from None


def selected():
    """Panelde düzenlenen kanal."""
    return ROOT["channel"].lower()


def slugs():
    return [c["slug"].lower() for c in ROOT["channels"]]


class _Config(collections.abc.MutableMapping):
    """Ortak anahtarlar ROOT'tan, diğerleri bağlamdaki kanalın ayarından gelir."""
    def _where(self, key):
        return ROOT if key in GLOBAL else _SETTINGS[current()]

    def __getitem__(self, key):
        return self._where(key)[key]

    def __setitem__(self, key, value):
        self._where(key)[key] = value

    def __delitem__(self, key):
        raise TypeError("ayar anahtarı silinemez")

    def __iter__(self):
        return iter(GLOBAL + SETTINGS)

    def __len__(self):
        return len(GLOBAL) + len(SETTINGS)

    def copy(self):
        return dict(self)


class _State(collections.abc.MutableMapping):
    """Panelde gösterilen anlık durum, kanal başına."""
    def __init__(self):
        self._by = {}

    def _d(self):
        return self._by.setdefault(current(), {"chat": False, "live": None, "error": "", "running": False, "announce": "auto"})

    def __getitem__(self, key):
        return self._d()[key]

    def __setitem__(self, key, value):
        self._d()[key] = value

    def __delitem__(self, key):
        raise TypeError("durum anahtarı silinemez")

    def __iter__(self):
        return iter(self._d())

    def __len__(self):
        return len(self._d())


CFG, STATE = _Config(), _State()


def _split(flat):
    return {k: flat[k] for k in GLOBAL}, {k: flat[k] for k in SETTINGS}


def load_flat(flat):
    """Tek ayarlı (eski) biçimdeki ayarı yükler: her kanal aynı ayarın kopyasını alır. Diske yazmaz."""
    root, settings = _split(validate(migrate(flat)))
    ROOT.clear()
    ROOT.update(root)
    _SETTINGS.clear()
    _SETTINGS[""] = settings
    for c in ROOT["channels"]:
        _SETTINGS[c["slug"].lower()] = copy.deepcopy(settings)


def _load():
    global _old_format
    raw = json.loads(CONFIG.read_text(encoding="utf-8")) if CONFIG.exists() else {}
    _old_format = any(k in raw for k in SETTINGS)
    if not raw.get("channels"):
        return load_flat(raw)
    if _old_format:  # eski sürümde ayar yalnızca seçili kanalda çalışırdı: o kanala taşınır, diğerleri boş başlar
        load_flat(raw)
        empty = _split(validate(migrate({k: raw[k] for k in GLOBAL if k in raw})))[1]
        for s in slugs():
            if s != selected():
                _SETTINGS[s] = copy.deepcopy(empty)
        return
    chans = [{k: v for k, v in c.items() if k != "settings"} for c in raw["channels"]]
    load_flat({"nick": raw.get("nick", ""), "channel": raw.get("channel", ""), "channels": chans, "running": raw.get("running", [])})
    for c in raw["channels"]:
        flat = validate(migrate({**ROOT, **c.get("settings", {})}))
        _SETTINGS[c["slug"].lower()] = _split(flat)[1]
        if c["slug"].lower() == selected():
            _SETTINGS[""] = copy.deepcopy(_SETTINGS[selected()])


def _write():
    if _old_format and CONFIG.exists() and not CONFIG.with_name("config.json.bak").exists():
        shutil.copy(CONFIG, CONFIG.with_name("config.json.bak"))  # eski tek ayarlı dosyanın yedeği
    data = {**ROOT, "channels": [{**c, "settings": _SETTINGS[c["slug"].lower()]} for c in ROOT["channels"]]}
    tmp = CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, CONFIG)  # yarım yazılmış ayar dosyası kalmasın


def save(flat):
    """Panelin düz ayarını kaydeder: ortak kısım herkese, kanal kısmı ayarın kendi 'channel' alanındaki kanala
    (panel o kanalın ayarını göstermişti; bu arada başka sekmede kanal değişse de ayar yanlış kanala yazılmaz).
    Seçili kanal ve çalışan kanallar sunucuda tutulur, gelen ayardaki eski kopyaları yok sayılır.
    Yeni eklenen kanal güvenli varsayılanla başlar (yazdırma modu açık); ilk kanal kurulum ayarını alır."""
    root, settings = _split(validate(flat))
    with _save_lock:
        owner, names = root["channel"].lower(), [c["slug"].lower() for c in root["channels"]]
        root["running"] = [s for s in ROOT["running"] if s in names]
        if ROOT["channel"].lower() in names:  # seçim yalnızca select() ile değişir
            root["channel"] = ROOT["channel"]
        per = {s: copy.deepcopy(settings) if s == owner else _SETTINGS.get(s) or _split(validate(migrate({**root})))[1]
               for s in names}
        per[""] = copy.deepcopy(settings) if not ROOT["channels"] else _SETTINGS[""]
        old_root, old_settings = copy.deepcopy(ROOT), dict(_SETTINGS)
        _replace(root, per)
        try:
            _write()
        except Exception:
            _replace(old_root, old_settings)
            raise


def _replace(root, per):
    """Ayarı yerinde değiştirir. Önce yeni değerler yazılır, sonra kaldırılan kanallar silinir: aynı anda işlenen
    bir mesaj ayarı hiçbir an boş görmez."""
    ROOT.update(root)
    _SETTINGS.update(per)
    for s in set(_SETTINGS) - set(per):
        del _SETTINGS[s]


def set_running(on):
    """Bağlamdaki kanalı başlatır ya da durdurur; uygulama yeniden açılınca da aynı durumda başlar."""
    with _save_lock:
        STATE["running"] = on
        ROOT["running"] = [s for s in ROOT["running"] if s != current()] + ([current()] if on else [])
        _write()


def set_dikkat_risk(value):
    """Chat penceresinden: bağlamdaki kanalın Dikkat risk eşiği (yüzde)."""
    value = int(value)
    if not 1 <= value <= 100:
        raise ValueError("Risk eşiği yüzde 1 ile 100 arası olmalı")
    with _save_lock:
        CFG["dikkat"]["risk"] = value
        _write()


def select(slug):
    """Panelde düzenlenecek kanalı değiştirir."""
    slug = slug.lower()
    if slug not in slugs():
        raise ValueError(f"'{slug}' kanalı listede yok")
    with _save_lock:
        ROOT["channel"] = next(c["slug"] for c in ROOT["channels"] if c["slug"].lower() == slug)
        _write()


_load()


def channel():
    """Bağlamdaki kanalın kaydı (slug, chatroom_id, broadcaster_user_id); henüz kanal eklenmediyse None."""
    return next((c for c in ROOT["channels"] if c["slug"].lower() == current()), None)
