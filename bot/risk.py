"""Risk modeli (deneysel): mesajın kural ihlali olma olasılığı, 0-1. Yapay zekâ değil, etiketli örneklerden öğrenen
lojistik regresyon: harf parçaları (3-4 harf), kelimeler ve elle tanımlı sinyaller (hakaret, emir, 'sen', meta,
cinsel ima, etiketleme ve bunların ikili birleşimleri) bir tabloda ağırlık alır, mesajın puanı ağırlıkların toplamıdır.
Ek kütüphane yok; bir mesajı puanlamak milisaniyenin altında sürer.
Etiketler (sohbet mesajı içerdiği için repoda değil): veri klasöründe dikkat-etiketler.json, [{text, label, tur}]; label '0' ya da 'R',
tur riskli mesajın türleri: H (hakaret / olumsuz), Y (meta yönlendirme), S (spam / reklam)."""
import json, math, random, re, zlib

DIM = 1 << 18  # özellik tablosunun boyu: parçalar bu kadar gözden birine düşer
SIGNALS = {   # sadeleşmiş (Türkçe harfsiz, küçük) metinde aranır
    "INS": r"(salak|aptal|gerizeka|mal\b|malm|ezik|kopek|cop\b|cope|nefret|gicik|uyuz|itici|igrenc|rezil|les\b|berbat|bos yap|sacma|"
           r"manyak|deli\b|sizofren|hasta\b|hastalik|dingil|lavuk|yavsak|serefsiz|haysiyet|pezevenk|ibne|orospu|kahpe|oc\b|occ|pic\b|"
           r"amk|aq\b|mk\b|sik|got|dot\b|tokat|dayak|dov|vur\b|vurs|olsun ya|olsun\b|oldur|fail|lowrp|hrp|cringe|maymun|ayi\b|kereste|"
           r"civik|zararl|tacizci|cenabet|kufur|boka|bok\b)",
    "IMP": r"\b(ara|arasana|arama|aramayin|git|gitme|gidin|gitsene|soyle|soylesene|yap|yapma|yapsana|kapa|kapat|sus|susun|otur|kalk|"
           r"gel|gelme|birak|at|atsana|vur|dov|al|alsana|ver|versene|bak|bakma|sor|dur)\b",
    "YOU": r"\b(sen|sana|seni|senin|siz|size|sizi|sizin)\b",
    "META": r"(meta|yonlendir|rr\b|ooc|oc olarak|offstream|off stream|discord|dc\b|yayininda|chatinde|rol pasi|admin|sunucuda yeni|"
            r"haberin olsun|gormesin)",
    "SEX": r"(domal|got|kalca|popo|seksi|sevis|yatal|escort|erp\b|latex|zoom yap|bacak|sokuyo|soksaydin|gobek)",
}
_SIG = {k: re.compile(v) for k, v in SIGNALS.items()}


def features(text, plain):
    """plain: dikkat.key() ile sadeleşmiş metin."""
    words = re.findall(r"[a-z]+", plain)
    out = set()
    for w in words:
        p = f" {w} "
        out.update("c" + p[i:i + n] for n in (3, 4) for i in range(len(p) - n + 1))
        out.add("w" + w)
    out.update("p" + a + " " + b for a, b in zip(words, words[1:]))  # yan yana kelime çiftleri: kelime sırası da sayılır
    sig = sorted(["L" + k for k, rx in _SIG.items() if rx.search(plain)] + (["L@"] if "@" in text else []))
    out.update(sig)
    out.update(a + "&" + b for i, a in enumerate(sig) for b in sig[i + 1:])
    return [zlib.crc32(f.encode()) % DIM for f in out]


class Model:
    def __init__(self, w=None, b=0.0):
        self.w, self.b = w or {}, b

    def score(self, feats):
        z = self.b + sum(self.w.get(f, 0.0) for f in feats)
        return 1 / (1 + math.exp(-max(-30, min(30, z))))

    def train(self, data, epochs=10, lr=0.01, l2=3e-3, pos_weight=4.0, seed=1, decay=0.3, fit=0):
        """data: [(özellikler, 0/1)]. Seyrek SGD; ihlal örnekleri az olduğu için pos_weight kat ağırlıklı.
        Ayarlar 2.405 etiketli mesajda 5 katlı çapraz doğrulamayla seçildi (AUC 0.79).
        fit: eğitim etiketlerinin bu oranı doğru tarafa (%50) düşünce durur; epochs üst sınırdır (zıt etiketli benzer metinler hiç oturmaz)."""
        rnd = random.Random(seed)
        data = list(data)
        for ep in range(epochs):
            rnd.shuffle(data)
            a = lr / (1 + ep * decay)
            for f, y in data:
                g = (self.score(f) - y) * (pos_weight if y else 1.0)
                self.b -= a * g
                for i in f:
                    self.w[i] = self.w.get(i, 0.0) * (1 - a * l2) - a * g
            if fit and sum((self.score(f) >= 0.5) == y for f, y in data) >= fit * len(data):
                break
        return self


USER_WEIGHT = 3  # senin düzeltmen benim etiketlerimden bu kat ağır sayılır


def from_labels(path, key, skip=()):
    """Etiket dosyasından model. key: dikkat.key; skip: eğitime alınmayacak metinlerin key() hali (ör. denenecek yayın).
    by='user' olan etiketler (düzeltmeler) skip'e takılmaz ve USER_WEIGHT kat sayılır."""
    return _from(json.load(open(path, encoding="utf-8")), key, skip)


def from_rows(rows, key):
    """Etiket satırlarından model (yayın değerlendirme: hepsi senin etiketin). Riskli/risksiz sayısı dengelenir (ceza incelemesi
    çoğunlukla riskli üretir) ve etiketlerin %98'i doğru tarafa düşene dek eğitilir (en çok 40 tur)."""
    data = [(features(r["text"], key(r["text"])[1]), int(r["label"] == "R")) for r in rows]
    pos = sum(y for _, y in data)
    pw = (len(data) - pos) / pos if pos else 1.0
    return Ensemble([Model().train(data, epochs=40, lr=0.05, decay=0.05, l2=1e-3, pos_weight=pw, fit=0.98, seed=s) for s in range(5)])


KINDS = {"H": "hakaret", "Y": "meta", "S": "spam"}  # etiketteki 'tur': riskli mesajın türleri (birden çok olabilir, ör. 'HY')


def heads(rows, key, min_class=5):
    """Türlere ayrılmış etiketlerden tek model, tür başına ayrı puan (Multi). Tür için pozitif: o türü taşıyan riskli; negatif: risksiz ve
    başka türden riskliler. Türü olmayan riskli (eski etiket) hiçbir türe girmez. Bir türde min_class'tan az pozitif varsa None (tek model kullanılır)."""
    rows = [r for r in rows if r["label"] == "0" or r.get("tur")]
    feats = [features(r["text"], key(r["text"])[1]) for r in rows]
    out = {}
    for k in KINDS:
        ys = [int(k in (r.get("tur") or "")) for r in rows]
        pos = sum(ys)
        if pos < min_class or len(ys) - pos < min_class:
            return None
        data, pw = list(zip(feats, ys)), (len(ys) - pos) / pos
        out[k] = Ensemble([Model().train(data, epochs=40, lr=0.05, decay=0.05, l2=1e-3, pos_weight=pw, fit=0.98, seed=s) for s in range(5)])
    return Multi(out)


class Multi:
    """Türlere göre puan; score() en yükseği (Dikkat eşiği ve tarama bununla çalışır)."""
    def __init__(self, parts):
        self.parts = parts

    def scores(self, feats):
        return {k: m.score(feats) for k, m in self.parts.items()}

    def score(self, feats):
        return max(self.scores(feats).values())


def _from(rows, key, skip):
    data = []
    for r in rows:
        k, plain = key(r["text"])
        user = r.get("by") == "user"
        if user or k not in skip:
            data += [(features(r["text"], plain), 0 if r["label"] == "0" else 1)] * (USER_WEIGHT if user else 1)
    return Ensemble([Model().train(data, seed=s) for s in range(5)]), len(data), sum(y for _, y in data)


class Ensemble:
    """Farklı karıştırma sıralarıyla eğitilmiş modellerin ortalaması: tek modelde eğitim sırası puanı oynatıyordu (dalgalanma)."""
    def __init__(self, models):
        self.models = models

    def score(self, feats):
        return sum(m.score(feats) for m in self.models) / len(self.models)
