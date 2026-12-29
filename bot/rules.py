"""Saf kural fonksiyonları: ağ ve veritabanı yok, hepsi test edilebilir."""
import difflib, functools, itertools, re, unicodedata

_EMOTE = re.compile(r"\[emote:\d+:[^\]]*\]")
_MENTION = re.compile(r"@\w+")
_WORD = re.compile(r"[^\W\d_]+")
_REPEAT = re.compile(r"(.)\1+")


_LEET = str.maketrans("013457$", "oieasts")  # rakamla yazım: 'seftal1' -> 'seftali'
# Benzer harfle yazım: 'øc', 'óç', 'оç' (Kiril о), 'ｏç' (geniş), '𝐨ç' (kalın) -> 'oç'. Türkçe harfler olduğu gibi kalır.
_LOOK = {"ø": "o", "ð": "d", "đ": "d", "ł": "l", "ß": "s", "æ": "a", "œ": "o", "ħ": "h", "ŧ": "t",
         "а": "a", "в": "b", "е": "e", "ё": "e", "з": "3", "и": "u", "к": "k", "м": "m", "н": "h", "о": "o", "п": "n", "р": "p",
         "с": "c", "т": "t", "ƽ": "s", "у": "y", "х": "x", "ш": "w", "ь": "b", "і": "i", "ј": "j", "ѕ": "s",
         "α": "a", "β": "b", "γ": "y", "δ": "d", "ε": "e", "η": "n", "ι": "i", "κ": "k", "μ": "u", "ν": "v", "ο": "o", "π": "n",
         "ρ": "p", "σ": "o", "ς": "c", "τ": "t", "υ": "u", "χ": "x", "ω": "w"}
for _c in map(chr, [*range(0xC0, 0x250), *range(0x370, 0x500), *range(0xFF01, 0xFF5F), *range(0x1D400, 0x1D800)]):
    _d = "".join(x for x in unicodedata.normalize("NFKD", _c) if not unicodedata.combining(x)).lower()
    if _c.lower() not in "çşğöüıi̇" and _d.isascii() and _d.isalnum() and _d != _c:
        _LOOK.setdefault(_c.lower(), _d)
_LEET.update(str.maketrans({k: _LEET.get(ord(v), v) if len(v) == 1 else v for k, v in _LOOK.items()}))
_SPACED = re.compile(r"(?<=\b\w)[\W_]+(?=\w\b)")  # tek harflerin arasındaki ayraç: 'ş e f', 's.e.f'
_PLAIN = {"ş": "s", "ç": "c", "ğ": "g", "ı": "i", "ö": "o", "ü": "u"}


def _lower(text):
    return text.replace("I", "ı").replace("İ", "i").lower()  # Türkçe küçük harf


def normalize(text):
    """Kaçamak yazımları tek biçime indirir: 'Ş E F T A L 1', 'ŞEFTAAALİ' -> 'şeftali'."""
    text = _lower(_EMOTE.sub(" ", text)).translate(_LEET)
    return _REPEAT.sub(r"\1", _SPACED.sub("", text))


def _pattern(word):
    # Tek yönlü: listedeki Türkçe harf, mesajdaki düz haliyle de eşleşir ('şeftali' <- 'seftali'),
    # ama mesajdaki Türkçe harf yalnızca kendisiyle eşleşir ('sik' yasakken 'sık' serbest).
    return "".join(f"[{c}{_PLAIN[c]}]" if c in _PLAIN else re.escape(c) for c in normalize(word))


@functools.cache
def _matcher(word, match):
    """Bir mesajda kelimeyi arayan fonksiyon; bulursa bulduğu metni, bulamazsa None döndürür."""
    if match == "exact":  # yazıldığı gibi: yalnızca büyük/küçük harf farkı yok sayılır ('oç' yasakken 'oc' ve 'oçç' serbest)
        pattern = re.compile(r"(?<!\w)" + re.escape(_lower(word)) + r"(?!\w)")
        return lambda text: (m := pattern.search(_lower(_EMOTE.sub(" ", text)))) and m.group()
    pattern = re.compile(_pattern(word))
    if match == "sensitive":  # harf dışındaki her şey atılır ('ornek bet', 'o-r-n-ek|bet' -> 'ornekbet'), ama bir sözcüğün başından başlar ('dinleme' 'inleme' sayılmaz)
        pattern = re.compile("".join(map(_pattern, _WORD.findall(normalize(word)))))
        def find(text):
            ws = _WORD.findall(normalize(text))
            joined, starts = "".join(ws), itertools.accumulate(map(len, ws), initial=0)
            return next((m.group() for i in starts if (m := pattern.match(joined, i))), None)
        return find
    if match == "group":  # hepsi mesajda geçerse, sıra önemsiz, ekli hâli de sayılır ('kerem aldatıyor' <- 'abla keremi aldatıyor musun')
        parts = [re.compile(_pattern(w)) for w in _WORD.findall(normalize(word))]
        def find(text):
            ws = _WORD.findall(normalize(text))
            got = [next((w for w in ws if p.match(w)), None) for p in parts]
            return " ".join(got) if parts and all(got) else None
        return find
    if match == "anywhere":  # başka kelimenin içinde de
        return lambda text: (m := pattern.search(normalize(text))) and m.group()
    # variants: kalıptaki her kelime mesajda art arda gelen kelimelerle tek tek eşleşir ('yarrak kafalı' <- 'yarrrrak kafalı')
    parts = [re.compile(_pattern(w)) for w in _WORD.findall(normalize(word))]
    def find(text):
        ws = _WORD.findall(normalize(text))
        return next((" ".join(ws[i:i + len(parts)]) for i in range(len(ws) - len(parts) + 1)
                     if all(p.fullmatch(w) for p, w in zip(parts, ws[i:]))), None)
    return find


_SEVERITY = {"dikkat": -1, "delete": 0, "standard": 1, "timeout": 2, "ban": 3}  # dikkat: silinmez, chatte yeşil işaretlenir


def blacklist_hit(text, words, allowed=()):
    """words: ayardaki kelime kayıtları. Mesajda geçen kayıtlardan cezası en ağır olanı ve bulunan metni döndürür:
    (kayıt, metin) ya da None. Eşitlikte listede önce gelen seçilir.
    allowed: serbest kelimeler; mesajda yazıldığı gibi (harf sıkıştırmadan) geçiyorsa aramadan önce metinden çıkarılır."""
    ok = {_lower(a.strip()) for a in allowed}
    text = re.sub(r"\w+", lambda m: " " if _lower(m.group()) in ok else m.group(), text) if ok else text
    hits = [(w, found) for w in words if w["word"].strip() and (found := _matcher(w["word"].strip(), w["match"])(text))]
    return max(hits, key=lambda h: _SEVERITY[h[0]["action"]], default=None)


def blacklist_action(count, strikes, action="standard"):
    """Mesaj her durumda silinir; dönen değer ek cezadır. 'standard' kullanıcının toplam ihlaline (count) göre tırmanır."""
    if action != "standard":
        return action
    return "delete" if count < strikes else "timeout" if count == strikes else "ban"


_VOWELS = re.compile("[aeiou]")  # Türkçe harfler _PLAIN ile sadeleştikten sonra


def _words(text):
    """Mesajın kelimeleri: noktalama atılır, Türkçe harfler sadeleşir, emote ve harf uzatma fark etmez."""
    return re.findall(r"\w+", normalize(text).translate(str.maketrans(_PLAIN)))


def _same(a, b):
    """Kelimeyi sessiz harfleri belirler ('geldin' ~ 'geledin', 'mo' ~ 'mu'): sesliler çıkarılınca aynı kalanlar, uzun kelimelerde (4+ sessiz) %80 ve üstü benzeyenler de aynı sayılır."""
    ka, kb = _VOWELS.sub("", a) or a, _VOWELS.sub("", b) or b  # sesliden ibaret kelime kendisiyle kıyaslanır
    return ka == kb or (min(len(ka), len(kb)) > 3 and difflib.SequenceMatcher(None, ka, kb).ratio() >= 0.8)


def similarity(a, b):
    """İki mesajın kelime benzerliği, 0-100 (eşleşen kelime / toplam kelime). Kelime sırası fark etmez."""
    x, y = _words(a), _words(b)
    if not x or not y:
        return 0
    left, matched = list(y), 0
    for w in x:  # her kelime diğer mesajda henüz eşleşmemiş benzer bir kelimeyle eşlenir
        i = next((i for i, v in enumerate(left) if _same(w, v)), None)
        if i is not None:
            del left[i]
            matched += 1
    return round(200 * matched / (len(x) + len(y)))


def spam_similarity(a, b):
    """Spam için benzerlik: kelime benzerliği ya da kısa mesajın harflerinin uzun mesajda sırayla geçme oranı, hangisi büyükse.
    Boşluk sayılmaz ('makaramı' ~ 'makara mı'), sona eklenen kelimeler oranı düşürmez; 3 harften kısa ortak parçalar sayılmaz."""
    x, y = ("".join(_words(t)) for t in (a, b))
    if not x or not y:
        return 0
    blocks = difflib.SequenceMatcher(None, x, y, autojunk=False).get_matching_blocks()
    return max(similarity(a, b), round(100 * sum(t.size for t in blocks if t.size >= 3) / min(len(x), len(y))))


def bot_patterns(bots):
    """Açık kalıplar: (örnek cümleler, kelime grupları)."""
    return [t["text"] for t in bots["templates"] if t["active"]], [g["text"] for g in bots["groups"] if g["active"]]


def bot_hit(text, templates, groups, percent):
    """Reklam botu kalıbı: örnek cümlelerden birine yeterince benzer ya da bir kelime grubunun hepsi geçiyorsa yakalanan kalıp, yoksa None.
    Grup kelimeleri kelime içinde de aranır ('google' -> 'googleden'); '@' birinin etiketlendiğini gösterir."""
    plain = normalize(text).translate(str.maketrans(_PLAIN))
    for g in groups:
        parts = normalize(g).translate(str.maketrans(_PLAIN)).split()
        if parts and all(p in plain for p in parts):
            return g
    return next((t for t in templates if similarity(t, text) >= percent), None)


def canned(text):
    """Botların hazır mesajlarını karşılaştırmak için metin: emote'suz ve en az 30 karakter, yoksa None (kısa mesajı herkes yazar)."""
    text = _EMOTE.sub("", text).strip()
    return text if len(text) >= 30 else None


def welcome_name(text, template):
    """Takip karşılama mesajı şablona uyuyorsa {kullanıcı} yerindeki adı, yoksa None. Ör. şablon '@{kullanıcı} Hoş geldin!'."""
    if "{kullanıcı}" not in template:
        return None
    before, after = (re.escape(" ".join(p.split())).replace(r"\ ", r"\s+") for p in template.split("{kullanıcı}", 1))  # boşluk sayısı önemsiz
    m = re.fullmatch(rf"\s*{before}\s*(\w+)\s*{after}\s*", text, re.I)
    return m.group(1) if m else None


def is_caps(text, min_letters):
    letters = [c for c in _MENTION.sub("", _EMOTE.sub("", text)) if c.isalpha()]
    return len(letters) >= min_letters and not any(c.islower() for c in letters)


def is_exempt(event, exempt_badges, exempt_names=()):
    """Yayıncı, muaf rozetlerden birini taşıyan ya da muaf isimlerde olan kişi (büyük/küçük harf fark etmez)."""
    sender = event["sender"]
    badges = (sender.get("identity") or {}).get("badges") or []
    return (sender["user_id"] == event["broadcaster"]["user_id"]
            or any(b.get("type") in exempt_badges for b in badges)
            or sender["username"].lower() in (n.lower() for n in exempt_names))


def mentions(text, nick):
    return re.search(rf"@{re.escape(nick)}\b", text, re.IGNORECASE) is not None
