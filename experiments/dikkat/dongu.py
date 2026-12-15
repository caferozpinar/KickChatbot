"""Dikkat döngüsü (deneysel): bir kanalın yayını varsayılan ayarlarla oynatılır, Dikkat'e düşen riskli mesajlar önceki
birkaç chat mesajıyla birlikte dikkat-dongu.tsv'ye yazılır; etiketlenince havuza eklenir. Yayın eğitimde olmadığı için
etiketlemeden önceki isabet dürüst ölçümdür: moderatörün Dikkat'te göreceği uyarıların kaçı gerçek ihlal.
  python3 dongu.py sec KANAL [GÜN]   GÜN (YYYY-AA-GG) verilirse o günden önceki son yayın, yoksa son yayın
  python3 dongu.py ekle DOSYA        DOSYA'da "sıra ETİKET" satırları (yalnızca riskliler; yazılmayan 0)"""
import datetime, json, sys
import sim
from sim import DATA, LABELS

OUT = DATA / "dikkat-dongu.tsv"
CONTEXT = 4  # her uyarının önünde gösterilen chat mesajı


def sec(ch, day=None):
    sim.SLUG = ch.lower()
    before = datetime.datetime.fromisoformat(day).timestamp() if day else None
    d = sim.build({}, before=before)
    msgs = d["messages"]
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(f"#\t{ch}\t{datetime.datetime.fromtimestamp(d['from']):%Y-%m-%d %H:%M}\t{len(msgs)} mesaj\n")
        n = 0
        for i, x in enumerate(msgs):
            if not any(w.startswith("risk") for w in x["why"]):
                continue
            for p in msgs[max(0, i - CONTEXT):i]:
                f.write(f"\t\t\t  {p['u']}: {p['c']}\n".replace("\n", " ").rstrip() + "\n")
            f.write(f"{n}\t{','.join(x['why'])}\t{ch}\t>> {x['u']}: {x['c']}".replace("\n", " ") + "\n")
            n += 1
    hours = (msgs[-1]["at"] - msgs[0]["at"]) / 3600
    print(f"{ch} {datetime.datetime.fromtimestamp(d['from']):%Y-%m-%d}: {hours:.1f} saat, {n} uyarı ({60 * hours / max(1, n):.1f} dk'da bir) -> {OUT}")


def ekle(path):
    lab = dict(line.split() for line in open(path) if line.strip())
    rows = json.load(open(LABELS, encoding="utf-8"))
    header, new = None, []
    for line in open(OUT, encoding="utf-8"):
        parts = line.rstrip("\n").split("\t", 3)
        if parts[0] == "#":
            header = f"{parts[1]}:{parts[2][:10]}"
        elif parts[0]:
            text = parts[3].split(": ", 1)[1]
            if lab.get(parts[0], "0") != "B":  # reklam botu eğitime girmez
                new.append({"text": text, "label": lab.get(parts[0], "0"), "src": header, "by": "claude-dongu"})
    hit = sum(r["label"] != "0" for r in new)
    json.dump(rows + new, open(LABELS, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    print(f"{header}: {len(new)} uyarının {hit}'i gerçek ihlal (%{100 * hit // max(1, len(new))}); havuza eklendi")


if __name__ == "__main__":
    {"sec": lambda: sec(*sys.argv[2:4]), "ekle": lambda: ekle(sys.argv[2])}[sys.argv[1]]()
