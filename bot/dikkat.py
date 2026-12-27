"""Dikkat akışı kuralları (deneysel). Aksiyon yok: her mesaj için Dikkat'e düşme nedenlerini ve o an dans olup olmadığını bulur.
Mesajlar zaman sırasıyla feed()'e verilir; canlı chatte de, kayıttan simülasyonda da aynı sınıf kullanılır."""
import collections, heapq, json, math, os, re, threading, time, traceback

from . import CFG, CURRENT, DATA, archive, db, risk, rules  # rules: botun kaçamak yazım sadeleştirmesi: 'Saaa', 'S.A' -> 'sa'

EMOTE = re.compile(r"\[emote:\d+:[^\]]*\]")
EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿]")
JOIN = re.compile("[️‍\U0001F3FB-\U0001F3FF]")  # emojiyi birleştiren ve ten rengi işaretleri sayılmaz

DEFAULTS = {
    "new_messages": 20,      # kanalda bundan az mesajı olan yeni sayılır
    "record": 2,             # en az bu kadar silinme / timeout / ban kaydı olan sicilli sayılır
    "dance_window": 60,      # dans: son bu kadar saniyede
    "dance_min": 20,         # en az bu kadar mesaj varsa ve
    "dance_share": 50,       # yüzde bu kadarı yalnızca emojiyse
    "spam_emojis": 20,       # emoji spamı: aynı kişiden bu kadar emoji
    "spam_seconds": 60,      # bu kadar saniye içinde (dans dışında)
    "common_users": 15,      # sıradan mesaj: kanal geçmişinde en az bu kadar farklı kişinin yazdığı kısa mesaj ('sa', 'selam')
    "trend_users": 3,        # ya da son 1 dakikada bu kadar farklı kişinin yazdığı kısa mesaj
    "risk": 50,              # risk modeli varsa: puanı yüzde bu kadar ve üstü olan mesaj Dikkat'e
    "budget": 1,             # ve 5 dakikada yaklaşık en fazla bu kadar: eşik son 30 dk'nın en riskli mesajlarına göre yükselir (0 = sınırsız)
    "risk_bonus": 5,         # yeni gelen ya da sicilliyse eşik bu kadar puan düşer (15 iken bütçe ikiye katlanıyordu)
    "pile_users": 4,         # toplu yüklenme: aynı ad/kelime bu kadar farklı kişinin riskli mesajında geçerse
    "pile_seconds": 180,     # bu kadar saniye içinde
    "pile_share": 30,        # ve o kelimeyi geçen mesajların yüzde bu kadarı riskliyse
}
SHORT = 12                   # şu an çok kişinin yazdığı mesaj bu kadar harfe kadar sıradan sayılır: uzun ortak metin baskın olabilir, gizlenmez
LONG = 25                    # kanal geçmişinde çok yazılmış mesaj bu kadar harfe kadar ('sa iyi yayınlar')
IMPORTANT = ("reklam", "bot", "spam", "mod", "ban", "sikayet", "link")  # bunlar geçen mesaj sıradan sayılmaz ('reklam girdi')
GREETINGS = {"sa", "as", "selam", "slm", "merhaba", "mrb", "helo", "halo", "hi", "hey", "hg", "hb", "hosgeldin", "hosbuldum", "hosbulduk",
             "iyiyayinlar", "iyigeceler", "gunaydin", "naber", "nbr"}  # kanal geçmişi yetmese de selam; yakın yazılışları da ('halloo')
LINK = re.compile(r"https?://|www\.|\w\.(com|net|org|tv|gg|io|me)\b", re.I)
VOWELS = set("aeiou")
PILE_STOP = set(("abla chat chate yayin bunu sunu onun benim senin bizim kanka gibi daha kadar icin olan oldu olur diye yine "
                 "artik zaten bence cidden harbi tamam guzel neden nasil olsun bosver seni sana adam adama").split())  # yüklenilen 'ad' olamaz


def near(a, b):
    """En çok bir harf farkı (eksik, fazla ya da değişik): 'helo' ~ 'halo' ~ 'hallo'."""
    if abs(len(a) - len(b)) > 1:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    return a[i + 1:] == b[i + 1:] or a[i:] == b[i + 1:] or a[i + 1:] == b[i:]


def bigrams(vocab):
    """Kanalın kelimelerinde harf ikililerinin sıklığı: rastgele basılmış kelimede alışılmadık ikililer çok olur."""
    big = collections.Counter(a + b for w in vocab for a, b in zip(f"^{w}", f"{w}$"))
    return big, sum(big.values()) or 1


def gibberish(w, vocab, big=None):
    """Kahkaha ('hahahaa', 'ksksks') ya da klavyeye rastgele basılmış kelime ('jskfksdwkd', 'asldoaudsoasdo'): kanalda bilinmiyor ve
    sesli harfi çok az, 4+ sessiz yan yana, harf ikilileri alışılmadık ya da az harfle kendini tekrar ediyor."""
    if len(w) >= 4 and len(re.sub(r"(.{1,3})\1+", r"\1", w)) <= 3:
        return True
    if len(w) < 5 or w in vocab:
        return False
    if sum(c in VOWELS for c in w) < 0.25 * len(w) or max(map(len, re.findall(r"[^aeiou]+", w)), default=0) >= 4:
        return True
    if big and sum(math.log((big[0][a + b] + 0.5) / big[1]) for a, b in zip(f"^{w}", f"{w}$")) / (len(w) + 1) < -6.8:
        return True
    return len(w) >= 8 and bool(re.search(r"(.{3,}).*\1", w)) and len(set(w)) < 0.5 * len(w)


def emojis(text):
    """(emoji sayısı, emoji dışındaki harf sayısı). Kick emote'u da, yazılan emoji de sayılır."""
    rest = EMOTE.sub("", text)
    n = len(EMOTE.findall(text)) + len(EMOJI.findall(JOIN.sub("", rest)))
    return n, len(re.sub(r"\W", "", EMOJI.sub("", rest)))


def key(text):
    """Mesajın sade hali: emote, rakam, işaret ve boşluk atılır, harf uzatma teke iner ('Saaa  !' -> 'sa')."""
    plain = rules.normalize(re.sub(r"@\w+", " ", EMOTE.sub(" ", text))).translate(str.maketrans(rules._PLAIN))
    k = rules._REPEAT.sub(r"\1", re.sub(r"[\W\d_]+", "", plain))
    return re.sub(r"(..)\1+", r"\1", k), plain  # hece tekrarı da teke iner: 'sasasa' -> 'sa', 'kdkdkd' -> 'kd'



def history(rows, users):
    """Kanal geçmişi: rows (mesaj, user_id). En az 'users' farklı kişinin yazdığı kısa mesajlar ('sa', 'iyi yayınlar') ve
    en az 3 kişinin kullandığı kelimeler."""
    seen, words = {}, {}
    for text, uid in rows:
        k, plain = key(text or "")
        if k and len(k) <= LONG:
            seen.setdefault(k, set()).add(uid)
        for w in set(re.findall(r"[a-z]+", plain)):
            words.setdefault(w, set()).add(uid)
    return {k for k, v in seen.items() if len(v) >= users}, {w for w, v in words.items() if len(v) >= 3}


class Watch:
    def __init__(self, cfg=None, counts=None, records=None, flagged=(), skip=(), common=(), vocab=(), model=None, streamer=""):
        """counts: kişinin kanaldaki önceki mesaj sayısı; records: önceki silinme/timeout/ban sayısı (user_id -> sayı).
        flagged: kara listedeki adlar; skip: sicili olsa da Dikkat'e düşmeyecek adlar (küçük harf).
        common: kanal geçmişinde çok kişinin yazdığı kısa mesajların key() hali; vocab: kanalda en az 3 kişinin kullandığı kelimeler.
        streamer: yayıncının adı; yalnızca onu etiketleyen boş mesaj Dikkat'e düşer (rolde dikkatini dağıtır).
        model: risk.Model; verilirse mesaj içeriğine bakılır, yeni ya da sicilli olmak tek başına Dikkat'e sokmaz, yalnızca eşiği düşürür."""
        self.c = {**DEFAULTS, **(cfg or {})}
        self.counts, self.records = collections.Counter(counts or {}), collections.Counter(records or {})
        self.flagged, self.skip, self.common, self.vocab = set(flagged), set(skip), set(common) | GREETINGS, set(vocab)
        self.big = bigrams(self.vocab)
        self.recent = collections.deque()      # dans için: (zaman, yalnızca emoji mi)
        self.trend = {}                        # key -> deque((zaman, user_id))
        self.emo = {}                          # user_id -> deque((zaman, emoji sayısı))
        self.spam = {}                         # user_id -> açık emoji spamı {id, n, start, last}
        self.mention = {}                      # kelime kökü -> deque((zaman, user_id, riskli mi))
        self.pile = None                       # açık toplu yüklenme kartı
        self.scores = collections.deque()      # son 30 dk'nın risk puanları: (zaman, puan)
        self.dance, self._id, self.model, self.streamer = False, 0, model, streamer.lower()

    def _dance(self, at, only):
        self.recent.append((at, only))
        while self.recent and at - self.recent[0][0] > self.c["dance_window"]:
            self.recent.popleft()
        n = len(self.recent)
        self.dance = n * 60 / self.c["dance_window"] >= self.c["dance_min"] and 100 * sum(o for _, o in self.recent) >= self.c["dance_share"] * n
        return self.dance

    def _ordinary(self, at, uid, k, plain, text):
        """'sıradan' (kısa ve kanalda çok yazılan, selam ya da şu an birçok kişinin yazdığı: 'sa' dalgası), 'rastgele' (klavye kahkahası)
        ya da False. Önemli kelime ya da link geçen mesaj hiçbir zaman sıradan değildir."""
        words = re.findall(r"[a-z]+", plain)
        if not k or LINK.search(text) or any(w.startswith(IMPORTANT) for w in words):
            return False
        rnd = [gibberish(w, self.vocab, self.big) for w in words]
        if any(rnd) and all(r or len(w) <= 2 or (w in self.vocab and len(w) <= 3) for r, w in zip(rnd, words)):
            return "rastgele"
        if len(k) > LONG:
            return False
        q = self.trend.setdefault(k, collections.deque())
        q.append((at, uid))
        while q and at - q[0][0] > 60:
            q.popleft()
        if k in self.common or (len(k) <= SHORT and len({u for _, u in q}) >= self.c["trend_users"]):
            return "sıradan"
        return "sıradan" if len(k) >= 4 and any(near(k, c) for c in self.common if abs(len(c) - len(k)) <= 1) else False

    def _spam(self, at, uid, n, dance):
        """Emoji spamı: aynı kişi kısa sürede çok emoji atınca tek kayıt açılır, sürdükçe o kayıt büyür. Dansta sayılmaz."""
        c, q = self.c, self.emo.setdefault(uid, collections.deque())
        if dance or not n:
            return None
        q.append((at, n))
        while q and at - q[0][0] > c["spam_seconds"]:
            q.popleft()
        s = self.spam.get(uid)
        if s and at - s["last"] <= c["spam_seconds"]:
            s["n"] += n
            s["last"] = at
            return {**s, "new": False}
        if sum(x for _, x in q) >= c["spam_emojis"]:
            self._id += 1
            self.spam[uid] = s = {"id": self._id, "n": sum(x for _, x in q), "start": q[0][0], "last": at}
            return {**s, "new": True}
        return None

    def _pile(self, at, uid, plain, risky):
        """Toplu yüklenme: aynı ad kısa sürede birçok kişinin riskli mesajında geçerse tek kart; aynı anda ateşlenen kelimeler aynı karta."""
        c, fired = self.c, []
        for s, w in {re.sub(r"(.)\1+", r"\1", w)[:4]: w for w in re.findall(r"[a-z]{4,}", plain) if w not in PILE_STOP}.items():
            q = self.mention.setdefault(s, collections.deque())
            q.append((at, uid, risky))
            while q and at - q[0][0] > c["pile_seconds"]:
                q.popleft()
            users = {u for _, u, r in q if r}
            if len(users) >= c["pile_users"] and 100 * sum(r for *_, r in q) >= c["pile_share"] * len(q):
                fired.append((s, w, users))
        p = self.pile
        if not fired:
            return None
        if p and at - p["last"] <= 60 or p and at - p["last"] <= c["pile_seconds"] and any(s in p["stems"] for s, *_ in fired):
            new = False
        else:
            self._id += 1
            self.pile = p = {"id": self._id, "stems": [], "words": [], "users": set(), "start": at}
            new = True
        p["last"] = at
        for s, w, users in fired:
            p["users"] |= users
            if s not in p["stems"]:
                p["stems"].append(s)
                p["words"].append(w)
        return {"id": p["id"], "words": p["words"], "users": len(p["users"]), "start": p["start"], "last": at, "new": new}

    def feed(self, m):
        """m: {at, user_id, username, content, exempt, deleted}.
        Döner: {why: nedenler, only: yalnızca emoji, dance, ordinary: atlandıysa 'sıradan' ya da 'rastgele', spam: açık emoji spamı ya da None}."""
        c, uid, name = self.c, m["user_id"], m["username"].lower()
        n, letters = emojis(m["content"] or "")
        only = n > 0 and letters == 0
        dance = self._dance(m["at"], only)
        k, plain = key(m["content"] or "")
        out = {"why": [], "only": only, "dance": dance, "ordinary": False, "spam": None, "risk": None, "pile": None}
        if m.get("exempt"):
            self.counts[uid] += 1
            return out
        why = out["why"]
        if m.get("deleted"):
            why.append("silindi")
        text = m["content"] or ""
        if self.streamer and f"@{self.streamer}" in text.lower() and not re.sub(r"@\w+|\W", "", EMOTE.sub("", text)):
            why.append("boş etiket")
        if name in self.flagged and not only and not self.model:  # modelsiz: kara listenin her yazılı mesajı
            why.append("kara liste")
        person = ["kara liste"] if self.model and name in self.flagged else []  # modelle: yalnızca eşiği düşürür
        if self.counts[uid] < c["new_messages"]:
            person.append("yeni" if self.counts[uid] else "ilk mesajı")
        if self.records[uid] >= c["record"]:
            person.append(f"sicil {self.records[uid]}")
        if name in self.skip:
            person = []
        if self.model and not only:  # içeriğe göre: sıradan ya da rastgele değilse risk puanı
            out["ordinary"] = self._ordinary(m["at"], uid, k, plain, m["content"] or "")
            if not out["ordinary"]:
                out["risk"] = s = round(100 * self.model.score(risk.features(m["content"] or "", plain)))
                q, k = self.scores, c["budget"] * 6
                while q and m["at"] - q[0][0] > 1800:
                    q.popleft()
                top = heapq.nlargest(k, (x for _, x in q)) if k else []
                q.append((m["at"], s))
                bonus = c["risk_bonus"] if person else 0
                if s >= c["risk"] - bonus and (len(top) < k or not k or s > top[-1] - bonus):  # 30 dk'da k'dan fazla geçmesin
                    why += [f"risk %{s}"] + person
                out["pile"] = self._pile(m["at"], uid, plain, s >= c["risk"])
        elif person and not only and name not in self.skip:  # yalnızca emoji kim atarsa atsın sorun değil
            out["ordinary"] = self._ordinary(m["at"], uid, k, plain, m["content"] or "")
            if not out["ordinary"]:
                why += person
        elif not only:
            self._ordinary(m["at"], uid, k, plain, m["content"] or "")  # dalgayı herkes oluşturur, yeni olmayanlar da
        if name not in self.skip:
            out["spam"] = self._spam(m["at"], uid, n, dance)
        self.counts[uid] += 1
        return out


# ---- canlı (deneysel): botun içinde kanal başına bir Watch, bütün kanallara ortak bir model. Aksiyon yok, yalnızca liste.
LABELS = DATA / "dikkat-etiketler.json"   # [{text, label, by}]; panelden öğretilenler by='user' ile eklenir
SKIP = DATA / "dikkat-istisna.txt"        # sicili olsa da Dikkat'e düşmeyecek isimler, satır başına bir isim
GAP = 1800  # kanal bu kadar sn sessiz kalınca (yayın bitti) Watch yeniden kurulur
_lock = threading.Lock()
_model, _training, _dirty, _tried = None, False, False, False
_watch = {}                                # kanal -> Watch ya da "hazırlanıyor"
_failed = {}                               # kanal -> Watch kurulamadığı an (her mesajda yeniden denenmesin)
ALERTS = collections.deque(maxlen=500)     # Dikkat listesi: {seq, ch, at, message_id, user_id, username, content, why | card}
_seq = 0


def _train():
    global _model, _training, _dirty
    try:
        while True:
            with _lock:
                if not _dirty:
                    return
                _dirty = False
            try:
                m = risk.from_labels(LABELS, key)[0] if LABELS.exists() else None
            except Exception as e:
                print(f"[dikkat] model eğitilemedi: {e}", flush=True)
                m = None
            with _lock:
                _model = m
                for w in list(_watch.values()):
                    if isinstance(w, Watch):
                        w.model = m
    finally:
        with _lock:
            _training = False  # hata olsa da sonraki öğretme yeniden eğitebilsin


def retrain():
    """Arka planda yeniden eğitir; art arda gelen istekler tek eğitimde birleşir."""
    global _dirty, _training, _tried
    with _lock:
        _dirty = _tried = True
        if _training:
            return
        _training = True
    threading.Thread(target=_train, daemon=True).start()


def _build(slug):
    """Kanal geçmişinden Watch kurar (birkaç saniye sürebilir; bu sırada gelen mesajlar Dikkat'e bakılmadan geçer)."""
    CURRENT.set(slug)
    w = None
    try:
        acts = "action IN ('delete', 'sil', 'timeout', 'ban')"
        counts = dict(db._q("SELECT user_id, COUNT(*) FROM messages GROUP BY user_id"))
        records = dict(db._q(f"SELECT user_id, COUNT(*) FROM violations WHERE {acts} GROUP BY user_id"))
        skip = {n.strip().lstrip("@").lower() for n in SKIP.read_text(encoding="utf-8").splitlines() if n.strip()} if SKIP.exists() else set()
        common = history(db._q("SELECT content, user_id FROM messages"), DEFAULTS["common_users"])
        w = Watch({"budget": CFG["dikkat"]["budget"], "risk": CFG["dikkat"]["risk"]}, counts, records, {n.lower() for n in archive.watchlist()}, skip, *common,
                  model=_model, streamer=slug)
        w.last = time.time()
    except Exception:
        traceback.print_exc()
        _failed[slug] = time.time()
    with _lock:
        if w:
            _watch[slug] = w
        else:
            _watch.pop(slug, None)


def _add(item):
    global _seq
    with _lock:
        _seq += 1
        ALERTS.append({**item, "seq": _seq})


def feed(slug, ev):
    """Moderasyondan sonra her chat mesajı için çağrılır (bağlam: o kanal)."""
    if not CFG["dikkat"]["enabled"]:
        _watch.pop(slug, None)
        return
    if _model is None:  # model yokken kişi kuralları chatin yarısını gösterir: hiç göstermemek daha iyi
        if LABELS.exists() and not _tried:
            retrain()
        return
    now, w = time.time(), _watch.get(slug)
    # shortcut: Watch'un sayaçları yayın boyunca büyür; yayın arası (GAP) yeniden kurulur, 7/24 açık chatte büyümeye devam eder
    if w is None or isinstance(w, Watch) and now - w.last > GAP:
        if now - _failed.get(slug, 0) < 60:
            return
        _watch[slug] = "hazırlanıyor"
        threading.Thread(target=_build, args=(slug,), daemon=True).start()
        return
    if not isinstance(w, Watch):
        return
    w.last, w.c["budget"], w.c["risk"] = now, CFG["dikkat"]["budget"], CFG["dikkat"]["risk"]
    s = ev["sender"]
    out = w.feed({"at": now, "user_id": s["user_id"], "username": s["username"], "content": ev["content"] or "",
                  "exempt": rules.is_exempt(ev, CFG["exempt_badges"], CFG["exempt_names"])})
    base = {"ch": slug, "at": now, "message_id": ev["message_id"], "user_id": s["user_id"], "username": s["username"], "content": ev["content"]}
    if out["why"]:
        _add({**base, "why": out["why"]})
    for kind in ("pile", "spam"):  # kart: aynı id'li kart güncellenir
        if out[kind]:
            _add({**base, "card": f"{kind}{out[kind]['id']}", "kind": kind, **{k: v for k, v in out[kind].items() if k != "id"}})


def status():
    with _lock:
        model = "hazır" if _model else "eğitiliyor" if _training else "yok"
        return {"model": model, "training": _training, "pending": _pending, "labels": LABELS.exists(), "channels": {k: "hazır" if isinstance(v, Watch) else v for k, v in _watch.items()}}


def marked(slug):
    """Chat penceresi: bu kanalda Dikkat'e düşen mesajların id'leri (kartlar hariç)."""
    with _lock:
        return [a["message_id"] for a in ALERTS if a["ch"] == slug and "why" in a]


def alerts(after=0):
    with _lock:
        if after > _seq:  # bot yeniden başladı, sayaç sıfırlandı: sayfa her şeyi yeniden alsın
            after = 0
        return [a for a in ALERTS if a["seq"] > after]


_file_lock = threading.Lock()


_pending = 0  # eğitilmeyi bekleyen etiket sayısı (yayın değerlendirmede toplu eğitim)


def teach(ch, message_id, label, train=True):
    """Moderatörün düzeltmesi: mesaj (kanalın kayıtlı mesajı) risksiz '0' ya da riskli 'R'. Etiket havuzuna yazılır, model yeniden eğitilir.
    Aynı metne daha önce senin verdiğin etiket varsa o değişir. train=False: yalnızca yazılır, eğitim train() ile toplu yapılır."""
    global _pending
    if label not in ("0", "R"):
        raise ValueError("Etiket 0 ya da R olmalı")
    row = db.message(str(message_id))
    if row is None or not row["content"]:
        raise ValueError("Mesaj bu kanalda yok")
    with _file_lock:
        rows = json.loads(LABELS.read_text(encoding="utf-8")) if LABELS.exists() else []
        old = next((r for r in rows if r.get("by") == "user" and r["text"] == row["content"]), None)
        if old:
            old["label"] = label
        else:
            rows.append({"text": row["content"], "label": label, "src": f"{ch}:panel", "by": "user"})
        tmp = LABELS.with_suffix(".tmp")
        tmp.write_text(json.dumps(rows, ensure_ascii=False, indent=0), encoding="utf-8")
        os.replace(tmp, LABELS)  # yarım yazılmış dosya etiketleri silmesin
    if train:
        retrain()
    else:
        with _lock:
            _pending += 1


def train():
    """Yayın değerlendirme: biriken etiketlerle tek seferde yeniden eğitir."""
    global _pending
    with _lock:
        _pending = 0
    retrain()


_known = (None, set())  # (etiket dosyasının değişme anı, etiketli metinlerin key() hali)


def labeled():
    global _known
    t = LABELS.stat().st_mtime if LABELS.exists() else None
    if t != _known[0]:
        _known = (t, {key(r["text"])[0] for r in json.loads(LABELS.read_text(encoding="utf-8"))} if t else set())
    return _known[1]


def replay(t0, t1, after_at, after_id, n=500):
    """Yayın değerlendirme: t0..t1 arasındaki mesajlar (at, id) sırasıyla, after'dan sonraki n tanesi; her birine modelin ham risk puanı.
    Muaflar ve yalnızca emote/emojiden oluşan mesajlar puanlanmaz (risk None); known: aynı metin (key) zaten etiketli."""
    if _model is None and LABELS.exists() and not _training:
        retrain()
    rows = db._q("SELECT id, at, user_id, username, content, deleted, exempt, identity FROM messages WHERE imported=0 AND at BETWEEN ? AND ? "
                 "AND (at > ? OR (at = ? AND id > ?)) ORDER BY at, id LIMIT ?", t0, t1, after_at, after_at, after_id, n)
    known, model, out = labeled(), _model, []
    for r in map(dict, rows):
        text = r["content"] or ""
        k, plain = key(text)
        try:
            color = (json.loads(r.pop("identity") or "null") or {}).get("color")
        except ValueError:
            color = None
        s = round(100 * model.score(risk.features(text, plain))) if model and k and not r["exempt"] else None
        out.append({**r, "color": color, "key": k, "risk": s, "known": k in known})
    return out


def selftest():  # tests/test_bot.py çağırır
    w = Watch(counts={1: 100, 2: 100, 3: 100}, records={3: 2, 4: 5}, skip={"muaf"}, common={"sa"})
    assert emojis("[emote:1:a][emote:2:b] 💃🏼💃🏼") == (4, 0) and emojis("selam 🙂") == (1, 5)
    assert key("Saaa  !!")[0] == "sa" and key("Sasasasa")[0] == "sa"
    assert near("helo", "halo") and near("halo", "hallo") and not near("helo", "hala1")
    assert w.feed({"at": 0, "user_id": 9, "username": "Yeni", "content": "nasılsınız"})["why"] == ["ilk mesajı"]
    assert w.feed({"at": 1, "user_id": 8, "username": "Yeni2", "content": "Saaa"})["ordinary"]          # 'sa' sıradan
    assert w.feed({"at": 1, "user_id": 7, "username": "Yeni3", "content": "reklam"})["why"] == ["ilk mesajı"]  # önemli kelime
    for i, t in enumerate(("helloooooo", "halloo", "halo", "jskfksdwkd", "asjkdhakdjhsad", "P6hahahaahhahaha")):
        r = w.feed({"at": 2, "user_id": 30 + i, "username": f"z{i}", "content": t})
        assert r["ordinary"] == ("rastgele" if i > 2 else "sıradan"), (t, r)
    assert gibberish("asldoaudsoasdoasdo", set()) and not gibberish("perilerini", set())
    assert w.feed({"at": 2, "user_id": 40, "username": "z40", "content": "ayıp ama hjsjsjdhskahsh"})["why"] == ["ilk mesajı"]  # yarısı yazı
    assert w.feed({"at": 2, "user_id": 1, "username": "Eski", "content": "selam"})["why"] == []
    assert w.feed({"at": 3, "user_id": 3, "username": "Sicilli", "content": "bugün yayın uzun mu"})["why"] == ["sicil 2"]
    assert w.feed({"at": 3, "user_id": 4, "username": "Muaf", "content": "bugün yayın uzun mu"})["why"] == []           # sicili var ama muaf
    for i, u in enumerate((20, 21, 22)):  # üç yeni kişi aynı kısa şeyi yazınca dalga: üçüncüsü atlanır
        r = w.feed({"at": 10 + i, "user_id": u, "username": f"y{u}", "content": "kdkdkd"})
    assert r["ordinary"]
    spams = [w.feed({"at": 20 + i * 2, "user_id": 2, "username": "Eski2", "content": "[emote:1:a]" * 4})["spam"] for i in range(7)]
    assert spams[3] is None and spams[4]["new"] and spams[4]["n"] == 20 and not spams[6]["new"] and spams[6]["n"] == 28, spams
    assert w.feed({"at": 40, "user_id": 3, "username": "Sicilli", "content": "[emote:1:a]"})["why"] == []  # sicillinin tek emojisi sorun değil
    d = Watch(counts={i: 100 for i in range(40)})
    for i in range(30):  # herkes emoji atıyor: dans, emoji spamı sayılmaz
        r = d.feed({"at": 100 + i, "user_id": i % 3, "username": "x", "content": "[emote:1:a]" * 3})
    assert r["dance"] and r["spam"] is None
    assert d.feed({"at": 130, "user_id": 1, "username": "x", "content": "sa"})["why"] == []  # dansta yazılan mesaj tek başına Dikkat'e düşmez
    bad, good = ["ozzan çöpe otur", "salak ozzan sus", "keremi ara abla"], ["bugün yayın güzel", "kolay gelsin herkese", "çok iyi rol"]
    m = risk.Model().train([(risk.features(t, key(t)[1]), y) for y, ts in ((1, bad), (0, good)) for t in ts * 20], lr=0.1, l2=0)
    r = Watch(counts={1: 100, 2: 0}, model=m)
    assert r.feed({"at": 0, "user_id": 1, "username": "a", "content": "salak ozzan otur"})["why"][0].startswith("risk")
    assert r.feed({"at": 1, "user_id": 2, "username": "b", "content": "kolay gelsin herkese"})["why"] == []  # yeni ama içerik temiz
    e = Watch(streamer="Yayinci")
    assert e.feed({"at": 0, "user_id": 5, "username": "x", "content": "@yayinci"})["why"].count("boş etiket") == 1
    assert "boş etiket" not in e.feed({"at": 1, "user_id": 5, "username": "x", "content": "@Yayinci selam abla"})["why"]
    for i, t in enumerate(("ozzan salak", "ozzan sus artık", "ozzan çöpe otur", "salak ozzan")):  # kişiler aynı ada yükleniyor
        p = r.feed({"at": 10 + i, "user_id": 50 + i, "username": f"k{i}", "content": t})["pile"]
    assert p and p["users"] == 5 and p["words"] == ["ozan"], p  # ilk riskli 'salak ozzan otur' da sayılır
    assert r.feed({"at": 15, "user_id": 60, "username": "k9", "content": "ozzan salak ya"})["pile"]["new"] is False  # aynı kart büyür
    b = Watch(counts={i: 100 for i in range(200)}, model=m, cfg={"budget": 1})  # 30 dk'da 6'dan fazla riskli mesaj geçmez
    n = sum(bool(b.feed({"at": i * 10, "user_id": i, "username": f"b{i}", "content": f"salak ozzan otur {i}"})["why"]) for i in range(150))
    assert 6 <= n <= 9, n
    r.flagged = {"kara"}
    assert r.feed({"at": 2, "user_id": 1, "username": "Kara", "content": "çok iyi rol"})["why"] == []  # kara listede ama içerik temiz
