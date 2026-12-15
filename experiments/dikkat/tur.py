"""Tekrarlı eğitim turu (deneysel).
  python3 tur.py sec [N] [KANAL...]   model etiketlerle eğitilir, bütün kanallardaki kayıtlı mesajlar puanlanır;
                              etiketsizlerden en riskli N (varsayılan 250) + kararsız (%40-60) 50 mesaj dikkat-tur.tsv'ye yazılır
  python3 tur.py ekle DOSYA   DOSYA'da "sıra ETİKET" satırları (yalnızca riskliler; yazılmayan 0); tur etiket havuzuna eklenir
Ölçüm hep elle etiketlenmiş yayın (by=claude-stream) üzerinde yapılır; o yayın eğitime girmez."""
import bisect, json, random, sqlite3, sys
from sim import DATA, LABELS, dikkat, risk

TUR = DATA / "dikkat-tur.tsv"


def model():
    rows = json.load(open(LABELS, encoding="utf-8"))
    test = [r for r in rows if r.get("by") == "claude-stream"]
    m, n, pos = risk.from_labels(LABELS, dikkat.key, {dikkat.key(r["text"])[0] for r in test})
    sc = [m.score(risk.features(r["text"], dikkat.key(r["text"])[1])) for r in test]
    y = [r["label"] != "0" for r in test]
    p, q = sorted(s for s, t in zip(sc, y) if t), sorted(s for s, t in zip(sc, y) if not t)
    auc = sum(bisect.bisect_left(q, s) for s in p) / (len(p) * len(q))
    flag = sum(s >= .5 for s in sc)
    tp = sum(t and s >= .5 for s, t in zip(sc, y))
    print(f"eğitim {n} örnek ({pos} ihlal) | elle etiketli yayında: AUC {auc:.3f}, %50 eşikte {flag} mesaj işaretlenir, "
          f"isabet %{100 * tp // max(1, flag)}, yakalanan {tp}/{sum(y)}")
    return m, {dikkat.key(r["text"])[0] for r in rows}


def sec(n=250, *channels):
    m, known = model()
    seen, scored = set(), []
    for db in sorted(DATA.glob("bot-*.db")):
        if channels and db.stem[4:] not in channels:
            continue
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        for (text,) in con.execute("SELECT content FROM messages WHERE imported=0 AND exempt=0 AND content != ''"):
            k, plain = dikkat.key(text)
            if len(k) < 3 or k in known or k in seen:
                continue
            seen.add(k)
            scored.append((m.score(risk.features(text, plain)), db.stem[4:], text))
    scored.sort(reverse=True)
    mid = [x for x in scored[n:] if .4 <= x[0] <= .6]
    pick = scored[:n] + random.Random(len(known)).sample(mid, min(50, len(mid)))
    print(f"{len(scored)} etiketsiz farklı mesaj puanlandı; %50 üstü {sum(s >= .5 for s, *_ in scored)}")
    with open(TUR, "w", encoding="utf-8") as f:
        for i, (s, ch, text) in enumerate(pick):
            f.write(f"{i}\t{round(100 * s)}\t{ch}\t{text.replace(chr(10), ' ')}\n")
    print(f"{len(pick)} mesaj -> {TUR}")


def ekle(path):
    lab = dict(line.split() for line in open(path) if line.strip())
    rows = json.load(open(LABELS, encoding="utf-8"))
    tur = 1 + max((int(r["by"][10:]) for r in rows if r.get("by", "").startswith("claude-tur")), default=0)
    new = []
    for line in open(TUR, encoding="utf-8"):
        i, _, ch, text = line.rstrip("\n").split("\t", 3)
        if lab.get(i, "0") != "B":  # reklam botu eğitime girmez
            new.append({"text": text, "label": lab.get(i, "0"), "src": f"{ch}:tur{tur}", "by": f"claude-tur{tur}"})
    json.dump(rows + new, open(LABELS, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    print(f"tur {tur}: {len(new)} etiket eklendi ({sum(r['label'] != '0' for r in new)} ihlal)")
    model()


if __name__ == "__main__":
    {"sec": lambda: sec(int(sys.argv[2]) if sys.argv[2:] else 250, *sys.argv[3:]), "ekle": lambda: ekle(sys.argv[2])}[sys.argv[1]]()
