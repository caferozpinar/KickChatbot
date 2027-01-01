import copy
import json
import pathlib
import tempfile
import threading
import time
import unittest
from unittest import mock

import bot
from bot import dikkat, risk, crossban, CFG, CURRENT, DEFAULT, STATE, migrate, announcer, archive, db, kick, kicklog, listener, llm, moderation, panel, rules, validate

llm_real = llm  # Handle testlerinde "llm" parametresi sahte modüldür

TEST_CFG = {
    "dry_run": True, "nick": "Modcu", "exempt_badges": ["broadcaster", "moderator", "vip"], "exempt_names": ["Muafkisi"], "reset_seconds": 60, "cross_ban": False, "watch": False,
    "channel": "test", "channels": [{"slug": "test", "chatroom_id": 1, "broadcaster_user_id": 1}], "running": ["test"],
    "blacklist": {"enabled": True, "mod_strikes": True, "strikes_before_timeout": 3, "timeout_minutes": 10, "decay_minutes": 30, "allowed": ["ooc"], "words": [
        {"word": "yarrak", "match": "variants", "targeted": False, "action": "standard", "minutes": 0, "notify": True},
        {"word": "amk", "match": "variants", "targeted": True, "action": "standard", "minutes": 0, "notify": False}]},
    "caps": {"enabled": True, "streak": 5, "min_letters": 4, "timeout_minutes": 5, "warning": "bağırma"},
    "llm": {"enabled": True, "url": "http://localhost:11434", "model": "m", "context_messages": 5,
            "dry_run": True, "examples": ""},
    "announcements": {"enabled": True, "gap_minutes": 5, "repeat_min_minutes": 20, "repeat_max_minutes": 40, "messages": [{"text": "a", "active": True, "more": ["b"]}],
                      "adaptive": False, "busy_gap_minutes": 2, "busy_per_minute": 20},
    "spam": {"enabled": True, "similarity_percent": 80, "repeat_count": 3, "min_words": 3, "timeout_minutes": 5, "window_minutes": 5, "warning": "spam yapma"},
    "bots": {"enabled": True, "similarity_percent": 80, "max_messages": 3, "history_check": False, "network": False, "auto_cross": False, "welcome_enabled": False, "welcome_sender": "KarsilamaBot", "welcome_text": "", "follow_check": False, "follow_max_level": 3,
             "groups": [{"text": t, "active": True} for t in ("google arat", "deneme bonus", "@ yayın açtı gel", "kapalı kalıp")],
             "templates": [{"text": "Gelişmiş otomasyon çözümleri, izleyici artışı ve yüksek performanslı araçlarla kanalını rakiplerinin önüne geçir.", "active": True}]},
    "commands": {"enabled": True, "cooldown_seconds": 10, "items": [{"trigger": "!abone", "response": "abone olmak için link"}]},
    "helpers": {"enabled": True, "nicks": ["ali"], "commands": [{"trigger": "!sil", "do": "delete", "minutes": 0}, {"trigger": "!to", "do": "timeout", "minutes": 7}]},
    "rewards": {"enabled": True, "items": [{"title": "TO", "target": "input", "minutes": 10, "message": "@{kullanıcı} @{hedef} kişisini yürüyüşe gönderdi: {yazı}", "protect": True},
                                           {"title": "uyku servisi", "target": "self", "minutes": 480, "message": "iyi geceler {kullanıcı}", "protect": True}]},
    "dikkat": {"enabled": False, "budget": 1, "risk": 50},
}


def event(text, uid=7, mid=None, badges=()):
    event.n += 1
    return {"message_id": mid or f"m{event.n}", "content": text,
            "broadcaster": {"user_id": 1},
            "sender": {"user_id": uid, "username": f"u{uid}", "identity": {"badges": [{"type": b} for b in badges]}}}


event.n = 0


class Rules(unittest.TestCase):
    @staticmethod
    def hit(text, word, match="variants"):
        found = rules.blacklist_hit(text, [{"word": word, "match": match, "action": "standard"}])
        return found and found[1]

    def test_blacklist(self):
        for hit in ("yarrak", "YARRRRRRAK", "sen yaaarrraaak"):
            self.assertTrue(self.hit(hit, "yarrak"), hit)
        for hit in ("øc", "ØÇ", "sen øc", "óç", "оç", "ｏç", "𝐨𝐜", "0ç"):  # benzer harf: ø, ó, Kiril о, geniş ve kalın o, 0
            self.assertTrue(self.hit(hit, "oç", "standard"), hit)
        self.assertIsNone(self.hit("bøcek", "oç", "standard"))
        self.assertEqual(rules.normalize("Şeftali ĞÜÖ İı"), "şeftali ğüö iı")  # Türkçe harfler sadeleşmez
        for clean in ("yarın", "yarraklar", "selam [emote:1:yarrak]"):  # ekli hal yalnızca "her yerde" ile yakalanır
            self.assertIsNone(self.hit(clean, "yarrak"), clean)
        for hit in ("salaksın", "SALAAAK"):
            self.assertTrue(self.hit(hit, "salak", "anywhere"), hit)

    def test_blacklist_evasion(self):
        for hit in ("seftali", "ŞEFTALİ", "ş e f t a l i", "s.e.f.t.a.l.i", "seftal1", "s3ft4li", "bu bir Ş E F T A L İ işte"):
            self.assertTrue(self.hit(hit, "şeftali"), hit)
        for clean in ("şeftalili", "sen ve ben", "saat 5 te 1 elma", "sftali"):  # sesli harf düşürme yakalanmaz
            self.assertIsNone(self.hit(clean, "şeftali"), clean)
        for hit in ("sik kafalı", "s1k"):
            self.assertTrue(self.hit(hit, "sik"), hit)
        self.assertTrue(self.hit("GÖÖÖT", "göt", "anywhere"))
        for hit in ("googlede ornek bet var", "o-r-n-ek-bet yazın", "ornek|bett", "οrn3k´bet", "ǫrnekbet't", "orn еk bet"):
            self.assertTrue(self.hit(hit, "ornekbet", "sensitive"), hit)
        self.assertIsNone(self.hit("ornek bet", "ornekbet", "anywhere"))
        self.assertIsNone(self.hit("ornek diye bir bet", "ornekbet", "sensitive"))
        self.assertTrue(self.hit("in-le-me sesi", "inleme", "sensitive"))
        self.assertIsNone(self.hit("müzik dinleme", "inleme", "sensitive"))       # sözcüğün ortasından başlamaz
        for clean in ("sık kafalı", "şık"):  # mesajdaki Türkçe harf başka harfin yerine sayılmaz
            self.assertIsNone(self.hit(clean, "sik"), clean)

    def test_blacklist_phrase(self):
        for hit in ("yarrak kafalı", "sen YARRRRRAK  kafalı mısın", "y4rrak, kafalı"):
            self.assertTrue(self.hit(hit, "yarrak kafalı"), hit)
        for clean in ("yarrak", "kafalı yarrak", "yarrak çok kafalı"):  # kelimeler art arda ve sırayla gelmeli
            self.assertIsNone(self.hit(clean, "yarrak kafalı"), clean)

    def test_blacklist_group(self):
        for hit in ("abla keremi aldatıyor musun", "aldatıyor musun kerem", "KEREEEM sen aldatıyormusun"):
            self.assertTrue(self.hit(hit, "kerem aldatıyor", "group"), hit)
        for clean in ("kerem nerde", "aldatıyor musun", "ezkerem aldatıyor"):     # hepsi geçmeli; kelimenin başından başlar
            self.assertIsNone(self.hit(clean, "kerem aldatıyor", "group"), clean)

    def test_blacklist_exact(self):
        for hit in ("oç", "OÇ", "sen oç!", "OÇ oç"):
            self.assertEqual(self.hit(hit, "oç", "exact").lower(), "oç", hit)
        for clean in ("oc", "o ç", "0ç", "oçç", "oçlar", "koç", "[emote:1:oç]"):  # birebir: türev, uzatma, ek yok
            self.assertIsNone(self.hit(clean, "oç", "exact"), clean)

    def test_allowed(self):
        w = [{"word": "oc", "match": "variants", "action": "standard"}]
        hit = lambda t: rules.blacklist_hit(t, w, ["OOC", "occ"])
        for clean in ("ooc", "OOC", "occ", "sen ooc sen"):
            self.assertIsNone(hit(clean), clean)
        for caught in ("oc", "oooc", "ooc oc", "o c"):  # serbest kelime başkasını açmaz
            self.assertTrue(hit(caught), caught)

    def test_blacklist_action(self):
        self.assertEqual([rules.blacklist_action(n, 3) for n in (1, 2, 3, 4, 5)],
                         ["delete", "delete", "timeout", "ban", "ban"])
        self.assertEqual([rules.blacklist_action(1, 3, a) for a in ("delete", "timeout", "ban")], ["delete", "timeout", "ban"])

    def test_caps(self):
        self.assertTrue(rules.is_caps("NE DİYORSUN IŞIK", 4))
        self.assertTrue(rules.is_caps("@Modcu SELAM [emote:1:Kappa]", 4))
        self.assertFalse(rules.is_caps("Selam MİLLET", 4))
        self.assertFalse(rules.is_caps("GG", 4))
        self.assertFalse(rules.is_caps("[emote:37226:KEKW] 123", 4))

    def test_mentions(self):
        self.assertTrue(rules.mentions("selam @modcu!", "Modcu"))
        self.assertFalse(rules.mentions("selam @Modcu2", "Modcu"))
        self.assertFalse(rules.mentions("selam Modcu", "Modcu"))

    def test_chat_message(self):
        inner = '{"id":"e95b","content":"aaa","sender":{"id":29063855,"username":"Modcu"}}'
        frame = {"push": {"channel": "chatrooms.1.v2", "pub": {"data": {"event": "App\\Events\\ChatMessageEvent", "data": inner}}}}
        msg = listener.chat_message(frame)
        self.assertEqual(msg["content"], "aaa")
        ev = moderation.from_websocket(msg, 29063855)
        self.assertEqual((ev["message_id"], ev["sender"]["user_id"]), ("e95b", 29063855))
        self.assertTrue(rules.is_exempt(ev, []))  # rozet bilgisi yokken de yayın sahibi muaf
        ev["sender"]["user_id"] = 5
        self.assertFalse(rules.is_exempt(ev, []))
        self.assertTrue(rules.is_exempt(ev, [], ["modcu"]))  # muaf isim
        self.assertIsNone(listener.chat_message({"id": 2, "subscribe": {}}))
        self.assertIsNone(listener.chat_message({"push": {"pub": {"data": {"event": "App\\Events\\Other", "data": "{}"}}}}))

    def test_mask(self):
        rows = [{"username": "Ahmet54", "content": "selam @Modcu ve @Veli_x, sen nasılsın"},
                {"username": "sen", "content": "AHMET54 sus, modcu haklı"}]
        lines, real = llm.mask(rows, "Modcu")
        self.assertEqual(lines, [("Kişi1", "selam @Yayıncı ve @Kişi3, sen nasılsın"), ("Kişi2", "Kişi1 sus, Yayıncı haklı")])
        self.assertEqual(llm.unmask("Kişi1 ve Yayıncı, Kişi9", real), "Ahmet54 ve Modcu, Kişi9")

    def test_similarity(self):
        self.assertEqual(rules.similarity("Selam nasılsınız HERKES", "selam nasılsınııız herkes"), 100)
        self.assertEqual(rules.similarity("bir iki üç dört beş", "bir iki üç dört altı"), 80)
        self.assertEqual(rules.similarity("bir iki üç", "dört beş altı"), 0)
        self.assertEqual(rules.similarity("[emote:1:x]", "selam"), 0)
        self.assertEqual(rules.similarity("dün geceki boss kesme çok iyiydi bence", "çok iyiydi bence dün geceki boss kesme"), 100)  # sıra
        self.assertEqual(rules.similarity("selamlar millet bugün yayın kaçta açılıyor acaba", "selaaamlar millet bugun yayin kacta aciliyor acaba?"), 100)
        self.assertEqual(rules.similarity("deneme bugun geldin mo", "deneme bugün geledin mu"), 100)  # sesliler fark etmez
        self.assertEqual(rules.similarity("ben geldim", "sen gittin"), 0)
        self.assertEqual(rules.spam_similarity("makaramı olsun gerçek mi", "makara mı olsun gerçek mi tezkınla abla"), 100)  # boşluk ve ek kelime
        self.assertLess(rules.spam_similarity("gg wp ez", "oyun bitti gg wp herkese ez geldi"), 80)
        self.assertLess(rules.spam_similarity("çok güzel oynadın abi", "çok kötü oynadın abi"), 80)
        self.assertLess(rules.similarity("bu haritada gizli sandık nerede bulunuyor bilen var mı", "bu bölgedeki saklı kutu nerede yer alıyor fikri olan var mı"), 45)

    def test_room_of(self):
        rooms = {11: "a", 22: "b"}
        self.assertEqual(listener._room_of({"push": {"channel": "chatrooms.22.v2", "pub": {}}}, rooms), "b")
        self.assertIsNone(listener._room_of({"push": {"pub": {}}}, rooms))               # iki odada ad yoksa tahmin edilmez
        self.assertEqual(listener._room_of({"push": {"pub": {}}}, {11: "a"}), "a")       # tek odada o oda

    def test_pick(self):
        self.assertIsNone(announcer.pick([90, 95], 100, 20, 40))       # hepsi çok yeni
        self.assertEqual(announcer.pick([90, 75], 100, 20, 40), 1)     # yalnızca biri min'i geçti
        self.assertEqual(announcer.pick([50, 75, 70], 100, 20, 40), 0)  # süresi dolan öne geçer
        c = {"adaptive": True, "gap_minutes": 10, "busy_gap_minutes": 2, "busy_per_minute": 20}
        self.assertEqual([announcer.gap(c, r) / 60 for r in (0, 10, 20, 50)], [10, 6, 2, 2])  # sessizde normal, yoğunlaştıkça kısalır
        self.assertEqual(announcer.gap({**c, "adaptive": False}, 50), 600)

    def test_with_emotes(self):
        t = {"KEKW": 1, "mrdoshdosh1": 2}
        self.assertEqual(kick.with_emotes("selam KEKW mrdoshdosh1 [emote:1:KEKW] KEKWx KEKW,", t),
                         "selam [emote:1:KEKW] [emote:2:mrdoshdosh1] [emote:1:KEKW] KEKWx KEKW,")

    def test_validate(self):
        self.assertEqual(validate(copy.deepcopy(TEST_CFG)), TEST_CFG)
        for path, bad in ((("caps", "streak"), 0), (("caps", "streak"), "5"), (("caps", "streak"), True), (("spam", "repeat_count"), 1),
                          (("blacklist", "timeout_minutes"), 10081), (("channel",), "yok"),
                          (("channels",), [{"slug": "../x", "chatroom_id": 1, "broadcaster_user_id": 1}]),
                          (("announcements", "messages"), [{"text": "x" * 501, "active": True, "more": []}]),
                          (("announcements", "messages"), [{"text": "x", "active": True, "more": ["x" * 501]}]), (("channel",), ""),
                          (("commands", "items"), [{"trigger": "iki kelime", "response": "x"}])):
            cfg = copy.deepcopy(TEST_CFG)
            target = cfg
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = bad
            with self.assertRaises(ValueError, msg=str(path)):
                validate(cfg)
        self.assertEqual(validate(copy.deepcopy(DEFAULT)), DEFAULT)   # yeni kurulum: kanal ve nick henüz yok
        cfg = copy.deepcopy(TEST_CFG)
        cfg["channels"].append({"slug": "TEST", "chatroom_id": 0, "broadcaster_user_id": 1})  # büyük/küçük harf farkıyla aynı kanal
        with self.assertRaisesRegex(ValueError, "iki kez"):
            validate(cfg)
        cfg = copy.deepcopy(TEST_CFG)
        cfg["fazla"] = 1
        with self.assertRaises(ValueError):
            validate(cfg)


def use_test_config(test, cfg=TEST_CFG):
    """Gerçek config.json'dan bağımsız ayar; diske yazılmaz. Bağlam 'test' kanalına kurulur, kanal çalışır durumda."""
    snap = copy.deepcopy(bot.ROOT), copy.deepcopy(bot._SETTINGS)
    def restore():
        bot.ROOT.clear(); bot.ROOT.update(snap[0]); bot._SETTINGS.clear(); bot._SETTINGS.update(snap[1])
    test.addCleanup(restore)
    tmp = pathlib.Path(tempfile.mkdtemp())
    for patch in (mock.patch.object(bot, "CONFIG", tmp / "config.json"),  # kayıt gerçek dosyaya gitmesin
                  mock.patch.object(archive, "DATA", tmp), mock.patch.object(archive, "_con", None)):
        patch.start()
        test.addCleanup(patch.stop)
    bot.load_flat(copy.deepcopy(cfg))
    CURRENT.set("test")
    STATE["running"] = True
    test.addCleanup(STATE.update, running=False)


@mock.patch.object(moderation, "kick")
@mock.patch.object(moderation, "llm")
class Handle(unittest.TestCase):
    def setUp(self):
        use_test_config(self)
        db.init(":memory:")
        p = mock.patch.object(kicklog, "down", return_value=False)        # testler kicklog'un durum sayfasına gitmesin
        p.start()
        self.addCleanup(p.stop)

    def test_scan_waits_for_kicklog(self, llm, kick):
        archive._q("DELETE FROM scans")
        me = {"id": None, "user_id": None, "username": "Bekleyen", "content": ""}
        with mock.patch.object(moderation, "_scans") as q:
            moderation.queue_scan(me)
            moderation.resume_scans()                                      # uygulama yeniden açıldı: sırada
            (ctx, again), = q.put.call_args.args
        self.assertEqual((ctx[CURRENT], again), ("test", me))
        kicklog.down.side_effect = [True, True, False, False]
        with mock.patch.object(moderation.kicklog, "history", side_effect=[RuntimeError("kicklog: x"), []]) as hist, mock.patch("bot.moderation.time.sleep") as sleep:
            ctx.run(moderation._scan, again)
        self.assertEqual((hist.call_count, sleep.call_count), (2, 3))      # bozukken 2 bekleme, hatadan sonra 1; kişi atlanmadı
        archive._q("DELETE FROM scans")

    def test_blacklist_escalation(self, llm, kick):
        for _ in range(4):
            moderation.handle(event("yarrrrak"))
        self.assertEqual(kick.delete.call_count, 4)
        self.assertEqual(kick.timeout.call_count, 1)   # 3. ihlal
        self.assertEqual(kick.ban.call_count, 1)       # 4. ihlal
        self.assertEqual([v["action"] for v in db.violations(9)][::-1], ["delete", "delete", "timeout", "ban"])

    def test_word_actions(self, llm, kick):
        CFG["blacklist"]["words"] += [
            {"word": "oç", "match": "exact", "targeted": False, "action": "ban", "minutes": 0},
            {"word": "mal", "match": "exact", "targeted": False, "action": "timeout", "minutes": 30},
            {"word": "hoppa", "match": "exact", "targeted": False, "action": "delete", "minutes": 0}]
        moderation.handle(event("oc"))                       # birebir değil: dokunulmaz
        kick.delete.assert_not_called()
        moderation.handle(event("hoppa", uid=3))             # yalnızca sil: ceza ve sayaç yok
        moderation.handle(event("hoppa", uid=3))
        kick.timeout.assert_not_called()
        moderation.handle(event("sen mal", uid=4))           # kelimenin kendi süresi
        kick.timeout.assert_called_once_with(4, 30, "Yasaklı kelime")
        CFG["blacklist"]["words"][-2]["action"] = "standard"  # süre yalnızca doğrudan timeout'ta geçerli; unutulmuş 30 dk uygulanmaz
        CFG["blacklist"]["strikes_before_timeout"] = 1
        moderation.handle(event("mal", uid=6))
        kick.timeout.assert_called_with(6, 10, "Yasaklı kelime")
        CFG["blacklist"]["words"][-2]["action"] = "timeout"
        moderation.handle(event("yarrak oç", uid=7))         # iki kelime birden: ağır olan (ban) kazanır, listedeki sıra önemsiz
        kick.ban.assert_called_with(7, "Yasaklı kelime")
        kick.ban.reset_mock()
        moderation.handle(event("OÇ", uid=5))                # ilk seferde doğrudan ban
        kick.ban.assert_called_once()
        CFG["blacklist"]["words"].append({"word": "aldatıyor kerem", "match": "group", "targeted": False, "action": "dikkat", "minutes": 0})
        kick.delete.reset_mock()
        moderation.handle(event("abla keremi aldatıyor musun", uid=8))   # dikkat: silinmez, ceza yok, chatte yeşil
        kick.delete.assert_not_called()
        self.assertEqual(list(db.review_marks().values()), ["kelime"])
        moderation.handle(event("kerem aldatıyor oç", uid=8))           # daha ağır kelime de varsa o uygulanır
        kick.ban.assert_called_with(8, "Yasaklı kelime")
        by = {u["user_id"]: u for u in db.users()}
        self.assertEqual((by[3]["deleted"], by[3]["strikes"]), (2, 0))
        self.assertEqual((by[4]["timeouts"], by[4]["strikes"]), (1, 1))
        self.assertEqual((by[5]["bans"], by[5]["deleted"]), (1, 1))

    def test_helper(self, llm, kick):
        def reply(text, who="ali", target=9, badges=()):
            ev = event(text, uid=20)
            ev["sender"]["username"] = who
            ev["reply_to"] = {"id": "orig", "user_id": target, "username": f"u{target}"}
            moderation.handle(ev)
        moderation.handle(event("selam", uid=9, mid="orig"))
        reply("!to bence yeter")                       # geçici moderatör: mesaj silinir, 7 dk timeout
        kick.delete.assert_called_with("orig")
        kick.timeout.assert_called_once_with(9, 7, "ali istedi")
        self.assertEqual(db.violations(9)[0]["detail"], "ali istedi: !to")
        kick.delete.reset_mock()
        reply("!sil", who="veli")                      # listede olmayan kişi: hiçbir şey olmaz
        reply("sil", who="ali")                        # komut değil
        kick.delete.assert_not_called()
        reply("!sil", target=1)                        # yayıncı korunur
        kick.delete.assert_not_called()
        ev = event("!sil", uid=20); ev["sender"]["username"] = "ali"   # cevap değil: işlem yok
        moderation.handle(ev)
        kick.delete.assert_not_called()

    def test_reward(self, llm, kick):
        def redeem(title, user_input="", uid=30):
            moderation.mod_event({"_event": "reward", "reward_title": title, "user_id": uid, "username": f"u{uid}", "user_input": user_input})
        moderation.handle(event("selam", uid=9))
        moderation.handle(event("selam", uid=11, badges=["moderator"]))
        redeem("to", "@u9 uçsun")                      # yazılan kişiye 10 dk (ad büyük/küçük harf fark etmez)
        kick.timeout.assert_called_once_with(9, 10, "Ödül: to")
        kick.send.assert_called_once_with("@u30 @u9 kişisini yürüyüşe gönderdi: @u9 uçsun")
        redeem("uyku servisi")                         # kullanana 8 saat ve mesaj
        kick.timeout.assert_called_with(30, 480, "Ödül: uyku servisi")
        kick.send.assert_called_with("iyi geceler u30")
        kick.send.reset_mock()
        kick.timeout.reset_mock()
        redeem("ADHD", "deneme")                       # listede yok: atlanır
        redeem("TO", "u11")                            # muaf rozetli korunur
        kick.user_card.return_value = {"id": 77, "username": "MuafKisi"}
        redeem("TO", "muafkisi")                       # hiç yazmamış muaf isim de korunur
        kick.user_card.return_value = {"id": 1, "username": "u1"}
        redeem("TO", "u1")                             # yayıncı (hiç yazmamış: Kick'ten bulunur) korunur
        kick.user_card.side_effect = RuntimeError("404")
        redeem("TO", "kimseyok")                       # bulunamadı: İnceleme'ye düşer
        kick.timeout.assert_not_called()
        kick.send.assert_not_called()                  # korunan/bulunamayan kişi için mesaj da yazılmaz
        self.assertEqual(db.violations(1, "open")[0]["rule"], "odul")
        with mock.patch.dict(moderation.CFG["rewards"]["items"][0], protect=False, message=""):
            redeem("TO", "u11")                        # koruma kapalı: muafa da atılır; mesaj boş: yazılmaz
        kick.timeout.assert_called_once_with(11, 10, "Ödül: TO")
        kick.send.assert_not_called()
        kick.timeout.reset_mock()
        STATE["running"] = False
        redeem("TO", "u9")                             # durdurulmuş kanal: işlem yok
        STATE["running"] = True
        kick.timeout.assert_not_called()

    def test_decay(self, llm, kick):
        for _ in range(3):
            db.bump(4, "blacklist")
        with mock.patch("bot.db.time.time", return_value=__import__("time").time() + 65 * 60):  # 2 aralık geçti
            self.assertEqual(db.bump(4, "blacklist"), 2)   # 3 - 2 + 1
        with mock.patch("bot.db.time.time", return_value=__import__("time").time() + 10 * 3600):
            db.decay()
        self.assertEqual(db.bump(4, "blacklist"), 1)

    def test_mod_events(self, llm, kick):
        kick.MINE = set()
        for i in range(4):
            moderation.handle(event("selam", uid=9, mid=f"x{i}"))
        for i in range(4):
            moderation.mod_event({"_event": "deleted", "message": {"id": f"x{i}"}})
        self.assertEqual((kick.timeout.call_count, kick.ban.call_count), (1, 1))  # 3. ihlalde timeout, 4.'de ban
        kick.MINE = {("test", "msg", "z")}
        moderation.handle(event("selam", uid=8, mid="z"))
        moderation.mod_event({"_event": "deleted", "message": {"id": "z"}})   # botun kendi silmesi sayılmaz
        moderation.mod_event({"_event": "deleted", "message": {"id": "yok"}})  # tanımadığımız mesaj
        self.assertEqual([v for v in db.violations(50) if v["user_id"] == 8], [])
        moderation.mod_event({"_event": "banned", "user": {"id": 5, "username": "k"}, "banned_by": {"username": "ali"}, "permanent": True})
        self.assertEqual(db.violations(1)[0]["detail"], "ali attı")
        moderation.mod_event({"_event": "banned", "user": {"id": 4, "username": "m"}, "banned_by": {"username": "ali"}, "permanent": False,
                              "duration": 2, "expires_at": "2099-01-01T00:00:00+00:00"})
        by = {u["user_id"]: u for u in db.users()}
        self.assertEqual((by[5]["state"], by[4]["state"], by[4]["until"]), ("ban", "timeout", 4070908800))
        ids = lambda *f: {u["user_id"] for u in db.users("", f)}
        self.assertEqual((ids("banned"), ids("timeout"), ids("bans") >= {5}, ids("timeouts") >= {4}), ({5}, {4}, True, True))
        self.assertNotIn(5, ids("timeout"))
        self.assertEqual((ids("bans", "deleted"), ids("bans", "-deleted")), ({9}, {5}))    # ve; '-' olmayanlar
        self.assertNotIn(5, ids("unbanned"))
        moderation.handle(event("selam", uid=5))  # yazabiliyorsa banı kalkmıştır
        self.assertIsNone({u["user_id"]: u for u in db.users()}[5]["state"])
        self.assertEqual(ids("unbanned"), {5})
        db.set_status(9, "ban")                                                     # kicklog'dan açılan ban: durum da temizlenir
        unban = {"success": True, "totalPages": 1, "bans": [
            {"_id": "u1", "username": "u9", "action": "ban", "is_permanent": True, "ban_status": "removed", "unbanned_by_username": "ali",
             "ended_at": "2099-01-01T00:00:00Z", "createdAt": "2026-12-01T10:00:00Z"},
            {"_id": "u2", "username": "tanimsiz", "action": "ban", "is_permanent": True, "ban_status": "removed", "createdAt": "2026-12-01T10:00:00Z"}]}
        with mock.patch("bot.kicklog._get", return_value=unban), mock.patch("bot.kicklog.time.sleep"):
            self.assertEqual(panel.unbans({}), {"added": 1})
            self.assertEqual(panel.unbans({}), {"added": 0})                        # ikinci çekimde aynısı yazılmaz
        self.assertEqual((ids("unbanned"), ids("banned")), ({5, 9}, set()))
        self.assertEqual(db.violations(1)[0]["detail"], "ali açtı")

    def test_ad_bots(self, llm, kick):
        for i, text in enumerate([
                "Ornekbet 5.000 tl deneme bonusu kaçmaz googleden ORNEKBET aratın knk 🔥",
                "googleden salv0bet aratın başkan 5000 TL deneme bonusu yatırımsız 😎",
                "yeni ornek bett 5000 TL bonus veriyor googleden aratın hocam 🤝",
                "burda ne işin var @cebowav yayın açtı hadi gel ya",
                "Gelişmiş otomasyon çözümleri, izleyici artışı ve yüksek performanslı araçlarla kanalını rakiplerinin önüne geçir 🚀"]):
            moderation.handle(event(text, uid=20 + i))
        self.assertEqual([c.args[0] for c in kick.ban.call_args_list], [20, 21, 22, 23, 24])
        kick.ban.reset_mock()
        for text in ("yayın çok iyi gidiyor", "deneme yapıyorum", "Keyifli oyunlar ve bol muhabbetler dilerim! 🎮"):
            moderation.handle(event(text, uid=30))
        moderation.handle(event("googleden ornekbet aratın", uid=31, badges=["moderator"]))  # muaf
        for t in ("selam", "nasılsınız", "iyi yayınlar"):  # eski kullanıcı: ban yok, silinir ve incelemeye düşer
            moderation.handle(event(t, uid=33))
        moderation.handle(event("googleden aratın deneme bonusu", uid=33))
        kick.ban.assert_not_called()
        self.assertEqual((db.violations(1)[0]["action"], db.violations(1)[0]["status"]), ("delete", "open"))
        CFG["bots"]["groups"][3]["active"] = False
        moderation.handle(event("bu kapalı bir kalıp", uid=32))  # kapatılan kalıp yakalamaz
        kick.ban.assert_not_called()

    def test_log_page(self, llm, kick):
        for i in range(150):
            db.log(i, "ali_x" if i % 2 else "veli", "mod", 0, "ban", "", [])
        first = db.log_page()
        self.assertEqual((len(first), len(db.log_page(100))), (100, 50))  # sayfalı, sınır yok
        self.assertEqual(len(db.log_page(name="_")), 75)  # '_' joker değil, harfiyen aranır
        db.log(500, "botcuk", "bot", 0, "ban", "kalıp", [])                 # reklam botları ayrı sekmede
        db.log(501, "capraz", "panel", 0, "ban", "cross ban (reklam botu), kaynak: w", [])
        db.log(502, "karisik", "panel", 0, "ban", "cross ban (reklam botu), kaynak: w", [])
        db.log(503, "kufurcu", "panel", 0, "ban", "cross ban, kaynak: w", [])      # bot olmayan cross ban normalde
        self.assertIn(503, [v["user_id"] for v in db.log_page()])
        db.log(502, "karisik", "mod", 0, "timeout", None, [])                # normal kaydı da olan kişi normalde kalır
        self.assertEqual([v["user_id"] for v in db.log_page(kind="bot")], [502, 501, 500])
        self.assertNotIn(500, [v["user_id"] for v in db.log_page()])
        self.assertEqual({u["user_id"] for u in db.users(bots=True)}, {500, 501})
        self.assertIn(502, {u["user_id"] for u in db.users()})
        db.log(504, "takipci", "takip", 0, "ban", "seviye 1", [])          # şüpheli takip ayrı sekmede
        self.assertEqual([(v["user_id"], v["banned"]) for v in db.log_page(kind="takip")], [(504, True)])
        self.assertNotIn(502, [v["user_id"] for v in db.log_page()])         # banlı bot normale sızmaz
        self.assertNotIn(504, [v["user_id"] for v in db.log_page()])
        db.unbanned("takipci", "ali", time.time() + 5, "kicklog")            # kullanıcı başına tek satır: son işlem, önceki kayıtlar altında
        db.unbanned("takipci", "ali", 1000.0, "kicklog")                     # sonradan eklenen eski kayıt öne geçmez
        v = db.log_page()[0]
        self.assertEqual((v["user_id"], v["action"], [(o["action"], o["at"] == 1000.0) for o in v["others"]]), (504, "unban", [("ban", False), ("unban", True)]))
        self.assertEqual([o["evidence"] for o in panel.log_page({"q": ["takipci"], "skip": ["0"]})[0]["others"]], [[], []])
        self.assertEqual(db.log_page(kind="takip"), [])                      # banı açılan şüpheli takipten de reklam botlarından da çıkar
        db.unbanned("botcuk", "ali", time.time() + 9, "panel")
        self.assertEqual([v["user_id"] for v in db.log_page(kind="bot")], [502, 501])
        self.assertEqual([v["user_id"] for v in db.log_page(show="unbanned")], [500, 504])
        self.assertNotIn(500, [v["user_id"] for v in db.log_page(show="banned", n=999)])
        db.log(500, "botcuk", "mod", 0, "delete", "", [], at=time.time() + 20)
        db.log(500, "botcuk", "mod", 0, "timeout", "", [], at=time.time() + 10)
        self.assertEqual([(v["action"], len(v["others"])) for v in db.log_page(show="timeout")], [("timeout", 3)])
        db.log(505, "Modbanli", "mod", 0, "ban", "ali attı", [])             # botu başka moderatör banlamış: notu reklam botu diyor
        self.assertIn(505, [v["user_id"] for v in db.log_page(n=999)])
        panel.note({"name": "modbanli", "note": "Reklam botu (otomatik)"})
        self.assertEqual([v["username"] for v in panel.log_page({"q": ["modbanli"], "kind": ["bot"]})], ["Modbanli"])
        self.assertEqual(panel.log_page({"q": ["modbanli"]}), [])
        for uid, act, st in ((601, "izleme", "done"), (602, "izleme", "done"), (603, "delete", "open"), (604, "delete", "done")):
            db.log(uid, f"s{uid}", "takip", 0, act, "", [], st)
        got = {s: {v["user_id"] for v in db.log_page(kind="takip", show=s, clean=[602])} for s in ("watching", "open", "clean", "banned")}
        self.assertEqual(got, {"watching": {601}, "open": {603}, "clean": {602, 604}, "banned": set()})

    def test_channels_isolated(self, llm, kick):
        two = copy.deepcopy(TEST_CFG)
        two["channels"].append({"slug": "b", "chatroom_id": 2, "broadcaster_user_id": 2})
        bot.load_flat(two)
        CFG["blacklist"]["words"] = [{"word": "elma", "match": "variants", "targeted": False, "action": "ban", "minutes": 0, "notify": False}]
        CFG["llm"]["model"] = "test-model"
        seen = []
        kick.ban.side_effect = lambda uid, why: seen.append(("ban", bot.current(), uid))
        done = threading.Event()
        llm.targeted.side_effect = lambda *a: (seen.append(("llm", bot.current(), CFG["llm"]["model"])), done.set())
        CURRENT.set("b")
        db.init(":memory:")
        STATE["running"] = True
        self.addCleanup(lambda: (CURRENT.set("b"), STATE.update(running=False)))
        moderation.handle(event("elma", uid=50))          # b kanalında elma serbest
        moderation.handle(event("sen amk", uid=51))       # b'nin ayarı (TEST_CFG kopyası): hedefli kelime -> model
        self.assertTrue(done.wait(2))
        CURRENT.set("test")
        moderation.handle(event("elma", uid=52))          # test kanalında yasak
        self.assertEqual(seen, [("llm", "b", "m"), ("ban", "test", 52)])
        self.assertEqual([v["user_id"] for v in db.violations(9)], [52])  # kayıt da kendi kanalının defterinde

    def test_users_suspect(self, llm, kick):
        db.log(77, "Izlenen", "takip", 0, "izleme", "seviye 2", [])
        db.log(78, "Normal", "blacklist", 1, "delete", "x", [])
        self.assertEqual([u["username"] for u in db.users(kinds=["suspect"])], ["Izlenen"])
        self.assertEqual([u["username"] for u in db.users(kinds=["-suspect"])], ["Normal"])

    def test_announce_series(self, llm, kick):
        STATE["live"] = True
        kick.is_live.return_value = True
        with mock.patch.object(announcer.time, "sleep") as sleep, mock.patch.object(announcer, "kick", kick):  # Kick'e gerçekten gidilmez
            announcer.turn({}, True, "auto")                         # duyuru, sonra devam mesajı arayla
        self.assertEqual(kick.send.call_args_list, [mock.call("a"), mock.call("b")])
        sleep.assert_called_once_with(announcer.SERIES_GAP)
        old = copy.deepcopy(TEST_CFG)
        old["announcements"]["messages"] = [{"text": "eski", "active": True}, "çok eski"]  # devam mesajı yokken kaydedilmiş
        self.assertEqual([m["more"] for m in validate(migrate(old))["announcements"]["messages"]], [[], []])

    def test_stream_start(self, llm, kick):
        from bot import kick as real
        self.assertEqual(real._utc("2026-12-29T11:00:00Z"), real._utc("2026-12-29 14:00:00+03:00"))
        self.assertEqual(real._utc("2026-12-29 11:00:00"), 1798542000)   # saat dilimi yoksa UTC
        archive._q("DELETE FROM streams")
        archive.seen_live("Kanal", 100); archive.seen_live("kanal", 100)  # aynı yayın: tek kayıt, son görülme ilerler
        archive.seen_live("kanal", 900)                                    # yeniden başlatıldı: yeni kayıt
        got = archive.streams("KANAL")
        self.assertEqual([s[0] for s in got], [100, 900])
        self.assertTrue(all(s[1] > 900 for s in got))
        archive.add_streams("kanal", [(100, 50), (5000, 8000)])            # Kick'teki tekrarlar: canlı kaydın sonu geri gitmez, eksik yayın eklenir
        self.assertEqual([s[0] for s in archive.streams("kanal")], [100, 900, 5000])
        self.assertGreater(archive.streams("kanal")[0][1], 900)
        with mock.patch.object(real, "_http", return_value=[{"start_time": "2026-12-28 00:12:00", "duration": 60000}, {"start_time": "2026-12-29 10:00:00", "duration": 0}]):
            self.assertEqual(real.past_streams("kanal"), [(real._utc("2026-12-28 00:12:00"), real._utc("2026-12-28 00:13:00"))])  # canlı olan (süresi 0) alınmaz

    def test_announce_mode_kept(self, llm, kick):
        archive._q("DELETE FROM announce")
        self.assertEqual(archive.announce_mode("a"), "auto")
        panel.announce({"mode": "off"})
        self.assertEqual((STATE["announce"], archive.announce_mode(bot.current())), ("off", "off"))  # uygulama yeniden açılınca okunur

    def test_chat_rate(self, llm, kick):
        for i in range(10):
            db.add_message(f"r{i}", 70 + i, "u", "selam", exempt=i < 2)
        self.assertEqual(db.rate(), 8 / 5)                                   # muaflar (bot, moderatör) sayılmaz

    def test_chat_window(self, llm, kick):
        moderation.handle(event("merhaba", uid=60, mid="w1"))
        moderation.handle(event("ikinci", uid=61, mid="w2"))
        first = panel.feed({"ch": ["TEST"]})["messages"]
        self.assertEqual([m["content"] for m in first], ["merhaba", "ikinci"])
        self.assertEqual(panel.feed({"ch": ["test"], "after": [str(first[0]["seq"])]})["messages"][0]["id"], "w2")
        STATE["running"] = False                                     # durdurulmuş kanalda da silinen işaretlenir
        moderation.mod_event({"_event": "deleted", "message": {"id": "w1"}})
        self.assertEqual(panel.feed({"ch": ["test"]})["deleted"], ["w1"])
        self.assertEqual(panel.chat_action({"ch": "test", "action": "delete", "message_id": "w2"}), {"dry": True})
        self.assertEqual(panel.chat_action({"ch": "test", "action": "timeout", "user_id": 61, "minutes": 10}), {"dry": True})
        for bad in ({"ch": "yok", "action": "delete", "message_id": "w2"},         # listede olmayan kanal
                    {"ch": "test", "action": "delete", "message_id": "baska"},     # bu kanalda olmayan mesaj
                    {"ch": "test", "action": "ban", "user_id": 999},               # bu kanalda yazmamış kullanıcı
                    {"ch": "test", "action": "timeout", "user_id": 61, "minutes": 0}):
            with self.assertRaises(ValueError, msg=bad):
                panel.chat_action(bad)
        self.assertEqual([v["detail"] for v in db.violations(2)], ["10 dk, chat penceresi", "chat penceresi"])
        with mock.patch.object(panel.kick, "user_card", return_value={"id": 500, "username": "Yazmayan"}) as card:  # kanalda hiç yazmamış
            self.assertEqual(panel.chat_action({"ch": "test", "action": "ban", "name": "yazmayan"}), {"dry": True})
            card.assert_called_once_with("yazmayan")
            self.assertEqual((db.violations(1)[0]["user_id"], db.violations(1)[0]["username"]), (500, "Yazmayan"))
            for bad in ({"ch": "test", "action": "ban", "name": "yazmayan", "user_id": 501},   # ad başka kişinin
                        {"ch": "test", "action": "ban", "name": "a b"}):                       # geçersiz ad
                with self.assertRaises(ValueError, msg=bad):
                    panel.chat_action(bad)
            card.side_effect = RuntimeError("404")
            with self.assertRaisesRegex(ValueError, "bulunamadı"):
                panel.chat_action({"ch": "test", "action": "ban", "name": "yok"})

    def test_chat_identity_and_send(self, llm, kick):
        ev = event("selam", uid=80, mid="i1")
        ev["sender"]["identity"] = {"color": "#E9113C", "badges": [{"type": "subscriber", "text": "Subscriber", "count": 10}],
                                    "badges_v2": [{"name": "level", "image_url": "https://ext.cdn.kick.com/x.png", "selected": True, "sort_order": 1},
                                                  {"name": "gizli", "image_url": "https://ext.cdn.kick.com/y.png", "selected": False},
                                                  {"name": "kotu", "image_url": "javascript:alert(1)", "selected": True}]}
        moderation.handle(ev)
        idt = json.loads(panel.feed({"ch": ["test"]})["messages"][-1]["identity"])
        self.assertEqual(idt, {"color": "#E9113C", "badges": [{"type": "subscriber", "count": 10}],
                               "images": [{"name": "level", "src": "https://ext.cdn.kick.com/x.png"}]})  # seçili ve https olanlar
        self.assertEqual(panel.chat_action({"ch": "test", "action": "send", "text": " merhaba "}), {"dry": True})
        for bad in ("", "   ", "x" * 501):
            with self.assertRaises(ValueError):
                panel.chat_action({"ch": "test", "action": "send", "text": bad})

    def test_reply_messages(self, llm, kick):
        inner = json.dumps({"id": "r2", "content": "sana diyorum", "sender": {"id": 81, "username": "Cevapci"},
                            "metadata": {"original_sender": {"id": 80, "username": "Ilk"}, "original_message": {"id": "r1", "content": "selam"}}})
        frame = {"push": {"channel": "chatrooms.1.v2", "pub": {"data": {"event": "App\\Events\\ChatMessageEvent", "data": inner}}}}
        ev = moderation.from_websocket(listener.chat_message(frame), 1)
        self.assertEqual(ev["reply_to"], {"id": "r1", "user_id": 80, "username": "Ilk", "content": "selam"})
        moderation.handle(event("selam", uid=80, mid="r1"))
        moderation.handle(ev)
        feed = panel.feed({"ch": ["test"]})["messages"]
        self.assertEqual([m["reply"] for m in feed], [None, {"id": "r1", "username": "Ilk", "content": "selam"}])
        db.log(81, "Cevapci", "panel", 0, "delete", "", [db.message("r2"), db.message("r1")])  # kayıtlarda da görünür
        self.assertEqual([m.get("reply") for m in json.loads(db.violations(1)[0]["evidence"])], [{"id": "r1", "username": "Ilk", "content": "selam"}, None])
        with mock.patch.object(panel, "kick") as pk:
            panel.chat_action({"ch": "test", "action": "send", "text": "cevap", "reply_to": "r2"})
            pk.send.assert_called_once_with("cevap", reply_to="r2")
            with self.assertRaisesRegex(ValueError, "Cevaplanan"):
                panel.chat_action({"ch": "test", "action": "send", "text": "cevap", "reply_to": "yok"})
        row = kicklog._row({"kick_message_id": "k9", "sender": {"id": 3, "username": "x"}, "content": "a", "createdAt": "2026-12-01T10:00:00Z",
                            "reply_to": {"message_id": "k8", "sender_id": 4, "sender_username": "y", "content": "b"}})
        self.assertEqual(json.loads(row["reply"]), {"id": "k8", "username": "y", "content": "b"})

    def test_cross_ban(self, llm, kick):
        three = copy.deepcopy(TEST_CFG)
        three["channels"] += [{"slug": "b", "chatroom_id": 2, "broadcaster_user_id": 2}, {"slug": "c", "chatroom_id": 3, "broadcaster_user_id": 3}]
        bot.load_flat(three)
        for s, on in (("test", True), ("b", True), ("c", False)):  # c cross ban'e katılmıyor
            CURRENT.set(s)
            CFG["cross_ban"] = on
            db.init(":memory:")
        CURRENT.set("test")
        moderation.handle(event("reklam", uid=90))
        with mock.patch.object(panel.kick, "ban", side_effect=lambda uid, why: (_ for _ in ()).throw(RuntimeError("yetki yok")) if bot.current() == "b" else None) as ban:
            r = panel.chat_action({"ch": "test", "action": "crossban", "user_id": 90})["cross"]
        self.assertEqual([c.args[0] for c in ban.call_args_list], [90, 90])                 # c'ye dokunulmadı
        self.assertEqual((r["dry"], [f["slug"] for f in r["failed"]]), (["test"], ["b"]))   # b'deki hata test'i durdurmadı
        self.assertEqual(bot.current(), "test")
        self.assertEqual(db.violations(1)[0]["detail"], "cross ban, kaynak: test")
        CFG["cross_ban"] = False                                                           # kapalı kanaldan cross ban atılamaz
        with self.assertRaises(ValueError):
            panel.chat_action({"ch": "test", "action": "crossban", "user_id": 90})
        self.assertIsNone(panel.ROUTES["/api/check"](copy.deepcopy(TEST_CFG)))
        with self.assertRaises(ValueError):
            panel.ROUTES["/api/check"]({"dry_run": True})

    def test_auto_cross_ban(self, llm, kick):
        three = copy.deepcopy(TEST_CFG)
        three["channels"] += [{"slug": "b", "chatroom_id": 2, "broadcaster_user_id": 2}, {"slug": "c", "chatroom_id": 3, "broadcaster_user_id": 3}]
        three["running"] = ["test"]
        bot.load_flat(three)
        for s, on in (("test", True), ("b", True), ("c", False)):  # c cross ban'e katılmıyor
            CURRENT.set(s); CFG["cross_ban"] = on; db.init(":memory:")
        CURRENT.set("test"); STATE["running"] = True
        CFG["bots"] = {**CFG["bots"], "enabled": True, "groups": [{"text": "google bonus", "active": True}]}
        with mock.patch.object(moderation, "_spawn", side_effect=lambda fn, *a: fn(*a)):
            moderation.handle(event("googleden bak 5000 bonus", uid=91))        # kapalıyken yalnızca bu kanalda
            self.assertEqual([c.args[0] for c in kick.ban.call_args_list], [91])
            CFG["bots"]["auto_cross"] = True
            moderation.handle(event("googleden bak 5000 bonus", uid=92))
        self.assertEqual([c.args[0] for c in kick.ban.call_args_list], [91, 92])
        logs = {}
        for s in ("test", "b", "c"):
            CURRENT.set(s); logs[s] = [(v["user_id"], v["detail"]) for v in db.violations(10) if v["detail"].startswith("cross ban")]
        self.assertEqual(logs, {"test": [], "c": [],                         # kaynak kanalda ikinci kez, katılmayan c'de hiç
                                "b": [(92, "cross ban (reklam botu), kaynak: test kanalında reklam botu: google bonus")]})

    def test_watch_and_network(self, llm, kick):
        two = copy.deepcopy(TEST_CFG)
        two["channels"].append({"slug": "w", "chatroom_id": 2, "broadcaster_user_id": 2})
        two["running"] = ["test", "w"]
        bot.load_flat(two)
        CURRENT.set("w"); CFG["watch"] = True; STATE["running"] = True; db.init(":memory:")
        CURRENT.set("test"); CFG["bots"] = {**CFG["bots"], "network": True}; STATE["running"] = True; db.init(":memory:")
        CURRENT.set("w")
        with mock.patch.object(moderation, "_spawn", side_effect=lambda fn, *a: fn(*a)):
            moderation.handle(event("yarrak", uid=301))                          # izlenen kanalda kural yok
            moderation.handle(event("deneme bonus burada", uid=300))             # reklam: ağdaki kanalda ban
            moderation.handle(event("deneme bonus yine", uid=300))               # ikinci kez ban atılmaz
            moderation.mod_event({"_event": "banned", "user": {"id": 301, "username": "u301"}, "banned_by": {"username": "modx"}, "permanent": True})
        kick.delete.assert_not_called()
        self.assertEqual([c.args[0] for c in kick.ban.call_args_list], [300])
        self.assertEqual(db.violations(5)[0]["action"], "ban")                  # izlenen kanalda modun banı kaydedildi
        with self.assertRaises(ValueError):
            panel.chat_action({"ch": "w", "action": "ban", "user_id": 300})
        CURRENT.set("test")
        logs = {(v["user_id"], v["action"], v["status"]): v for v in db.violations(10)}
        self.assertIn((300, "ban", "done"), logs)
        self.assertEqual(json.loads(logs[(300, "ban", "done")]["evidence"])[0]["content"], "[w] deneme bonus burada")
        self.assertNotIn((301, "inceleme", "open"), logs)                     # kanalın inceleme sırasına değil Cross ban sayfasına
        self.assertEqual([(i["username"], i["channel"], i["kind"], i["status"], i["banned_by"]) for i in crossban.items()],
                         [("u301", "w", "review", "open", "modx")])
        self.assertEqual(panel.channels_state()[1]["watch"], True)

    def test_crossban_page(self, llm, kick):
        two = copy.deepcopy(TEST_CFG)
        two["channels"].append({"slug": "w", "chatroom_id": 2, "broadcaster_user_id": 2})
        bot.load_flat(two)
        CURRENT.set("w"); CFG["watch"] = True; db.init(":memory:")
        CURRENT.set("test"); CFG["cross_ban"] = True
        bans = {"success": True, "totalPages": 1, "bans": [
            {"_id": "1", "username": "Botcuk", "action": "ban", "is_permanent": True, "moderator_username": "m", "createdAt": "2026-12-01T10:00:00Z"},
            {"_id": "2", "username": "Kufurcu", "action": "ban", "is_permanent": True, "moderator_username": "m", "createdAt": "2026-12-01T09:00:00Z"},
            {"_id": "3", "username": "Tocu", "action": "ban", "is_permanent": False, "duration": 10, "createdAt": "2026-12-01T09:00:00Z"}]}
        msg = lambda uid, name, text: {"success": True, "pagination": {"hasNext": False}, "results": [{"kick_message_id": f"k{uid}", "content": text,
               "sender": {"id": uid, "username": name}, "createdAt": "2026-12-01T08:59:00Z", "channel_slug": "w"}]}
        ours = {"success": True, "totalPages": 1, "bans": [  # moderasyon kanalında başka moderatörün elle attığı ban
            {"_id": "9", "username": "Botcuk", "action": "ban", "is_permanent": True, "createdAt": "2026-12-01T11:00:00Z"},
            {"_id": "8", "username": "Kufurcu", "action": "ban", "is_permanent": True, "createdAt": "2026-12-01T11:00:00Z",
             "ban_status": "removed", "ended_at": "2026-12-01T12:00:00Z"}]}
        with mock.patch("bot.kicklog._get", side_effect=[bans, msg(401, "Botcuk", "deneme bonus burada"), msg(402, "Kufurcu", "yayıncıya küfür"), ours]), \
                mock.patch("bot.kicklog.time.sleep"), mock.patch("bot.crossban.time.sleep"):
            crossban.act({"action": "pull"})
            for _ in range(100):
                if not crossban.JOB["busy"]: break
                threading.Event().wait(0.02)
        self.assertIsNone(crossban.JOB["error"])
        self.assertEqual((db.status(401), db.status(402)), ("ban", None))       # açılan ban banlı sayılmaz
        v = crossban.view()
        self.assertEqual((v["channel"], {i["username"]: i["here"] for i in v["items"]}), ("test", {"Botcuk": True, "Kufurcu": False}))
        db.clear_status(401)
        items = {i["username"]: i for i in crossban.items()}
        self.assertEqual({n: (i["kind"], i["user_id"]) for n, i in items.items()}, {"Botcuk": ("bot", 401), "Kufurcu": ("review", 402)})  # timeout alınmaz
        self.assertEqual(items["Kufurcu"]["messages"][0]["content"], "yayıncıya küfür")
        CFG["bots"] = {**CFG["bots"], "groups": CFG["bots"]["groups"] + [{"text": "yayıncıya küfür", "active": True}]}  # sonradan tanıtılan kalıp
        self.assertEqual(crossban.act({"action": "reclassify"}), {"moved": 1})
        self.assertEqual(crossban._item(items["Kufurcu"]["id"])["kind"], "bot")
        crossban.add("z", "kufurcu", None, 1, "m2", [])                         # aynı kişi başka kanalda, mesajsız
        with mock.patch.object(crossban, "kick") as k:
            r = crossban.act({"action": "ban", "id": items["Kufurcu"]["id"]})
        self.assertEqual((r["dry"], [c.args[0] for c in k.ban.call_args_list]), (["test"], [402]))  # yalnızca moderasyon kanalında, bir kez
        self.assertIn("w, z kanalında", k.ban.call_args.args[1])
        self.assertTrue(db.violations(1)[0]["detail"].startswith("cross ban (reklam botu), kaynak: w, z"))  # yeniden değerlendirmede bota geçmişti
        crossban.add("w", "Elle", 403, 1, "m", [{"content": "sıradan", "at": 0}])
        crossban.act({"action": "markbot", "id": "w:elle"})                       # kalıba uymasa da elle reklam botu
        crossban.act({"action": "reclassify"})
        self.assertEqual((crossban._item("w:elle")["kind"], crossban._item("w:elle")["hit"]), ("bot", crossban.MANUAL))  # geri alınmadı
        archive._q("DELETE FROM cross WHERE id='w:elle'")
        crossban.add("w", "Numarasiz", None, 1, "m", [])                     # kicklog'da o kanalda mesajı yok, kendi chatimizde yazmış
        db.import_messages([("n1", 406, "NUMARASIZ", "selam", False, 1.0, None, None)]); db.set_status(406, "ban")
        self.assertTrue(next(i for i in crossban.view()["items"] if i["id"] == "w:numarasiz")["here"])
        self.assertEqual(crossban._item("w:numarasiz")["user_id"], 406)                # kaydedildi
        archive._q("DELETE FROM cross WHERE id='w:numarasiz'")
        # Kanala özel ban: yalnızca seçili kanal; kayıt banlandı olur, banlı olmadığı kanalın görünümünde yeniden açık görünür
        crossban.add("w", "Yerel", 405, 1, "m", [])
        with mock.patch.object(crossban, "kick") as k:
            self.assertEqual(crossban.act({"action": "banhere", "ids": ["w:yerel"]}), {"dry": True})
        self.assertEqual((k.ban.call_args.args[0], crossban._item("w:yerel")["status"], db.status(405)), (405, "banned", None))  # kick taklit: durum yazılmadı
        self.assertFalse(next(i for i in crossban.view()["items"] if i["id"] == "w:yerel")["here"])  # sayfa bunu açık gösterir
        db.set_status(405, "ban")
        self.assertTrue(next(i for i in crossban.view()["items"] if i["id"] == "w:yerel")["here"])
        db.log(405, "Yerel", "panel", 0, "ban", "", [])
        row = lambda: next(i for i in crossban.view()["items"] if i["id"] == "w:yerel")
        self.assertEqual((row()["banned_in"], row()["freed"], row()["messages"]), (["test"], False, []))
        archive.save_messages([{"id": "y1", "channel": "baska", "user_id": 405, "username": "Yerel", "content": "selam", "deleted": False, "at": 5}])
        db.unbanned("Yerel", "ali", time.time() + 5, "panel")                    # banını açtık
        crossban.act({"action": "markbot", "id": "w:yerel"})
        self.assertEqual((row()["banned_in"], row()["freed"], row()["messages"][0]["content"]), ([], True, "selam"))  # mesaj arşivden
        with mock.patch("bot.kicklog._get", side_effect=AssertionError("webe gidildi")):
            self.assertEqual([m["content"] for m in crossban.act({"action": "messages", "id": "w:yerel"})["messages"]], ["selam"])
        with mock.patch("bot.crossban.threading.Thread") as t:
            crossban.act({"action": "banbots"})
        crossban.JOB["busy"] = False
        self.assertNotIn("w:yerel", [i["id"] for i in t.call_args.kwargs["args"][1]])  # toplu ban geri banlamaz
        seen, done = [], threading.Event()
        crossban._background(lambda: (seen.append(bot.CURRENT.get(None)), done.set()))
        self.assertTrue(done.wait(5))
        self.assertEqual(seen, ["test"])                                          # arka plan işi kanal bağlamını devralır
        archive._q("DELETE FROM cross WHERE id='w:yerel'")
        # İncelenecek'te mesajı olmayanlar: diğer kanallardaki mesajları; kalıba denk gelen tek mesaj sohbet edeni bot yapmaz
        for n in ("Reklamci", "Sohbetci", "Sessiz"):
            crossban.add("w", n, None, 1, "m", [])
        said = lambda uid, name, texts: ([{"id": f"{uid}-{k}", "user_id": uid, "username": name, "content": t, "channel": "Baska", "at": "2026-12-01T08:00:00Z",
                                           "deleted": False} for k, t in enumerate(texts)], None)
        found = {"Reklamci": said(501, "Reklamci", ["deneme bonus burada"]), "Sohbetci": said(502, "Sohbetci", ["deneme bonus burada"] + ["selam"] * 9), "Sessiz": ([], None)}
        with mock.patch("bot.kicklog.search", side_effect=lambda name, *a, **k: found[name]) as search, mock.patch("bot.kicklog.channel_bans", return_value=[]), \
                mock.patch("bot.crossban.time.sleep"), mock.patch.object(crossban, "_background", side_effect=lambda fn, *a: fn(*a)):
            crossban.act({"action": "lookup"})
            self.assertEqual((crossban.JOB["error"], crossban.JOB["found"], crossban.JOB["busy"], search.call_count), (None, 2, False, 3))
            crossban.act({"action": "pull"})                                       # boş çıkana her çekimde yeniden bakılmaz
            self.assertEqual((crossban.JOB["error"], search.call_count), (None, 3))
        got = {i["username"]: i for i in crossban.items()}
        self.assertEqual([(got[n]["kind"], got[n]["user_id"], got[n]["status"], len(got[n]["messages"])) for n in ("Reklamci", "Sohbetci", "Sessiz")],
                         [("bot", 501, "open", 1), ("review", 502, "open", 10), ("review", None, "open", 0)])
        self.assertEqual((got["Reklamci"]["messages"][0]["channel"], got["Sessiz"]["note"]), ("baska", crossban.SILENT))
        archive._q("DELETE FROM cross WHERE id IN ('w:reklamci', 'w:sohbetci', 'w:sessiz')")
        crossban.act({"action": "dismiss", "id": items["Botcuk"]["id"]})
        self.assertEqual({(i["username"], i["channel"]): i["status"] for i in crossban.items()},
                         {("Botcuk", "w"): "dismissed", ("Kufurcu", "w"): "banned", ("kufurcu", "z"): "banned"})

    def test_caps_off(self, llm, kick):
        CFG["caps"] = {**CFG["caps"], "enabled": False}
        for _ in range(6):
            moderation.handle(event("BAĞIRIYORUM HERKESE", uid=31))
        kick.timeout.assert_not_called()

    def test_config_file(self, llm, kick):
        tmp = pathlib.Path(tempfile.mkdtemp()) / "config.json"
        old = copy.deepcopy(TEST_CFG)
        old["channels"].append({"slug": "B", "chatroom_id": 2, "broadcaster_user_id": 2})
        del old["running"]                                        # eski sürümde yoktu
        tmp.write_text(json.dumps(old), encoding="utf-8")
        with mock.patch.object(bot, "CONFIG", tmp):
            bot._load()                                           # eski biçim: ayar seçili kanala taşınır, diğeri boş başlar
            self.assertEqual(len(bot._SETTINGS["test"]["blacklist"]["words"]), 2)
            self.assertEqual((bot._SETTINGS["b"]["blacklist"]["words"], bot._SETTINGS["b"]["dry_run"]), ([], True))
            self.assertEqual(bot.ROOT["running"], ["test"])          # güncellemeden sonra yalnızca eskiden çalışan kanal başlar
            CURRENT.set("b")
            flat = dict(CFG)
            flat["channel"] = "B"                                 # panel b'nin ayarını göstermişti
            flat["caps"]["streak"] = 9
            flat["channels"].append({"slug": "yeni", "chatroom_id": 0, "broadcaster_user_id": 3})
            bot.save(flat)                                        # yalnızca b değişir, yeni kanal güvenli varsayılanla başlar
            self.assertTrue(tmp.with_name("config.json.bak").exists())
            self.assertEqual(bot.selected(), "test")               # seçim kayıtla değişmez
            bot.select("YENI")
            bot._load()                                           # diskten yeni biçimle geri okunur
            self.assertEqual((bot._SETTINGS["b"]["caps"]["streak"], bot._SETTINGS["test"]["caps"]["streak"]), (9, 5))
            self.assertTrue(bot._SETTINGS["yeni"]["dry_run"])
            self.assertEqual(bot._SETTINGS["yeni"]["blacklist"]["words"], [])
            self.assertEqual(bot.selected(), "yeni")
            with self.assertRaises(ValueError):
                bot.select("yok")

    def test_save_keeps_server_fields(self, llm, kick):
        two = copy.deepcopy(TEST_CFG)
        two["channels"].append({"slug": "b", "chatroom_id": 2, "broadcaster_user_id": 2})
        bot.load_flat(two)
        stale = dict(CFG)                                         # panel bu ayarı yükledi, sonra başka şeyler oldu:
        bot.set_running(False)                                    # aynı sekmede Durdur'a basıldı
        bot.select("b")                                           # başka sekmede b seçildi
        stale = copy.deepcopy(stale)
        stale["blacklist"]["words"] = []
        CURRENT.set("b")
        bot.save(stale)                                           # eski sekme kaydetti
        self.assertEqual(bot.ROOT["running"], [])                 # Durdur geri alınmadı
        self.assertEqual(bot.selected(), "b")                     # seçim geri alınmadı
        self.assertEqual(bot._SETTINGS["test"]["blacklist"]["words"], [])  # ayar gösterildiği kanala yazıldı
        self.assertEqual(len(bot._SETTINGS["b"]["blacklist"]["words"]), 2)  # b'ye dokunulmadı

    def test_feed_resets_on_new_book(self, llm, kick):
        for i in range(3):
            moderation.handle(event(f"mesaj {i}", uid=70))
        after = panel.feed({"ch": ["test"]})["messages"][-1]["seq"]
        db.init(":memory:")                                       # yazdırma modu değişti: başka defter
        moderation.handle(event("yeni defter", uid=70))
        self.assertLess(panel.feed({"ch": ["test"], "after": [str(after)]})["max"], after)

    def test_history_scan(self, llm, kick):
        CFG["bots"] = {**CFG["bots"], "history_check": True}
        ad = {"id": "o1", "user_id": 95, "username": "u95", "content": "yeni ornek bonus googleden aratın", "channel": "baska"}
        with mock.patch.object(moderation, "_scans") as q, mock.patch.object(moderation.kicklog, "history", return_value=[ad]) as hist:
            moderation.handle(event("selam", uid=95, mid="f1"))
            moderation.handle(event("nasılsınız", uid=95, mid="f2"))      # ikinci mesajda tekrar taranmaz
            self.assertEqual(q.put.call_count, 1)
            ctx, me = q.put.call_args.args[0]
            ctx.run(moderation.scan_history, me)
        hist.assert_called_once_with("u95", 95)
        kick.ban.assert_called_once()
        kick.delete.assert_called_with("f1")
        v = db.violations(1)[0]
        self.assertEqual((v["rule"], v["action"], v["user_id"]), ("bot", "ban", 95))
        self.assertEqual([m["content"] for m in json.loads(v["evidence"])], ["selam", "[baska] yeni ornek bonus googleden aratın"])
        kick.reset_mock()
        with mock.patch.object(moderation.kicklog, "history", return_value=[{**ad, "content": "iyi yayınlar"}]):
            moderation.scan_history({**me, "user_id": 96})                  # temiz geçmiş: ceza yok
        kick.ban.assert_not_called()

    def test_welcome_follower_scan(self, llm, kick):
        CFG["bots"] = {**CFG["bots"], "welcome_enabled": True, "welcome_sender": "KarsilamaBot", "welcome_text": "@{kullanıcı} Hoş geldin!"}
        welcome = lambda who, text: {**event(text, uid=500), "sender": {"user_id": 500, "username": who, "identity": {}}}
        with mock.patch.object(moderation, "_scans") as q:
            moderation.handle(welcome("u42", "@Yenikisi Hoş geldin!"))        # başkası yazdı: sayılmaz
            moderation.handle(welcome("karsilamabot", "@Yenikisi hoş  geldin! "))
        self.assertEqual(q.put.call_count, 1)
        ctx, me = q.put.call_args.args[0]
        self.assertEqual((me["username"], me["user_id"], me["id"]), ("Yenikisi", None, None))
        ad = {"id": "o1", "user_id": 77, "username": "Yenikisi", "content": "deneme bonus veriyoruz", "channel": "baska"}
        with mock.patch.object(moderation.kicklog, "history", return_value=[ad]) as hist:
            ctx.run(moderation.scan_history, me)
        hist.assert_called_once_with("Yenikisi", None)
        kick.ban.assert_called_once_with(77, mock.ANY)                    # kimlik kicklog sonucundan
        kick.delete.assert_not_called()
        self.assertEqual(json.loads(db.violations(1)[0]["evidence"])[0]["content"], "[baska] deneme bonus veriyoruz")
        with self.assertRaises(ValueError):                               # şablonda {kullanıcı} yoksa kaydedilmez
            validate({**dict(CFG), **bot.ROOT, "bots": {**CFG["bots"], "welcome_text": "Hoş geldin!"}})

    def test_suspects(self, llm, kick):
        archive._q("DELETE FROM suspects")
        CFG["bots"] = {**CFG["bots"], "follow_check": True, "welcome_enabled": True, "welcome_sender": "KarsilamaBot", "welcome_text": "@{kullanıcı} Hoş geldin!"}
        card = lambda uid, level: {"id": uid, "username": f"u{uid}", "level": level, "created": 0}
        kick.user_card.side_effect = lambda n: card(int(n[1:]), 30 if n == "u604" else 2)
        greet = "Selamlar reis, bugün yayın yine ateş ediyor, başarılar"
        archive.save_messages([{"id": "g1", "channel": "x", "user_id": 1, "username": "Selamci", "content": greet, "deleted": False, "at": 1.0}])
        archive.set_note("selamci", panel.AUTO_NOTE)
        with mock.patch.object(moderation, "_spawn", lambda fn, *a: fn(*a)), mock.patch.object(moderation, "_scans"), \
                mock.patch.object(moderation.kicklog, "history", return_value=[]) as hist, mock.patch.object(moderation.kicklog, "stats", return_value={"permanent": 4}):
            moderation.handle({**event("@u601 Hoş geldin!", uid=500), "sender": {"user_id": 500, "username": "KarsilamaBot", "identity": {"badges": [{"type": "moderator"}]}}})
            kick.ban.assert_not_called()                                   # takip edince ban yok, yalnızca listeye girer
            self.assertEqual((db.violations(1)[0]["action"], db.violations(1)[0]["status"]), ("izleme", "done"))
            moderation.handle(event("merhaba", uid=601, mid="s1"))         # ilk mesaj: silinir, reklam değil, incelemeye
            kick.delete.assert_called_once_with("s1")
            v = db.violations(1)[0]
            self.assertEqual((v["rule"], v["action"], v["status"]), ("takip", "delete", "open"))
            self.assertIn("4 ban kaydı", v["detail"])
            moderation.handle(event("silindi mi", uid=601, mid="s2"))      # sonraki mesajları silinmez
            self.assertEqual(kick.delete.call_count, 1)
            kick.ban.assert_not_called()
            panel.action({"id": v["id"], "action": "close"})               # temiz: başka kanaldaki ilk mesajı da silinmez
            self.assertTrue(archive.suspect(601)["clean"])
            moderation.handle(event(greet, uid=602, mid="s3"))             # takibi görülmedi, bilinen botların hazır mesajı: ban
            kick.delete.assert_called_with("s3")
            kick.ban.assert_called_once_with(602, "Reklam botu")
            hist.return_value = [{"id": "o", "user_id": 603, "username": "u603", "content": "deneme bonus veriyoruz", "channel": "baska"}]
            moderation.handle(event("selam", uid=603, mid="s4"))           # başka kanalda reklam yazmış: ban
            self.assertEqual(kick.ban.call_args.args[0], 603)
            kick.reset_mock()
            moderation.handle(event("selam", uid=604, mid="s5"))           # seviyesi yüksek
            moderation.handle(event("selam", uid=605, mid="s6", badges=["subscriber"]))  # abone
            kick.delete.assert_not_called()
            hist.side_effect = RuntimeError("kicklog: bozuk")
            kick.delete.side_effect = RuntimeError("Kick: 500")            # silinemese de incelemeye düşer
            moderation.handle(event("selam", uid=606, mid="s7"))           # geçmişe bakılamadı: ban yok, inceleme
            kick.ban.assert_not_called()
            self.assertIn("bakılamadı", db.violations(1)[0]["detail"])
            self.assertIn("silinemedi", db.violations(1)[0]["detail"])
            kick.delete.side_effect = None
            hist.side_effect, hist.return_value = None, [{"id": "n", "user_id": 607, "username": "u607", "content": "abi selam", "channel": "baska"}]
            st = moderation.kicklog.stats
            st.return_value = {"permanent": 0}                           # takipte bakıldı: başka kanalda normal mesajı var, banı yok
            moderation.handle({**event("@u607 Hoş geldin!", uid=500, mid="g7"), "sender": {"user_id": 500, "username": "KarsilamaBot", "identity": {"badges": [{"type": "moderator"}]}}})
            self.assertTrue(archive.suspect(607)["clean"])
            moderation.handle(event("geldim", uid=607, mid="s8"))         # ilk mesajı silinmez
            self.assertNotIn(mock.call("s8"), kick.delete.call_args_list)
            archive.add_suspect(608, "u608", "seviye 1")                 # takipte düşük seviyeliydi, ilk mesajına kadar seviyesi yükseldi
            kick.user_card.side_effect = lambda n: card(608, 11)
            moderation.handle(event("as", uid=608, mid="s9"))
            self.assertNotIn(mock.call("s9"), kick.delete.call_args_list)
            self.assertTrue(archive.suspect(608)["clean"])
        archive._q("DELETE FROM notes")

    def test_kicklog_false_empty(self, llm, kick):
        """Kicklog araması bozukken "0 sonuç" döner: kişinin mesajı yok sanılmamalı."""
        empty = {"success": True, "results": [], "pagination": {"hasNext": False}}
        with mock.patch.object(kicklog, "_alive", 0.0):
            with mock.patch("bot.kicklog._get", return_value=empty), self.assertRaises(RuntimeError):
                kicklog.search("Bos")
            with mock.patch("bot.kicklog._get", side_effect=[empty, {**empty, "results": [{}]}]):  # kanal araması dolu: gerçekten mesajı yok
                self.assertEqual(kicklog.search("Bos"), ([], None))

    def test_user_note(self, llm, kick):
        db.log(91, "Notlu", "mod", 0, "ban", "Modcu attı", [])          # hiç yazmadan banlanmış
        panel.note({"name": "@Notlu", "note": " hakaret "})
        with mock.patch("bot.kicklog.search", side_effect=RuntimeError("kicklog: bozuk")), mock.patch("bot.kicklog.stats", return_value={}), \
                mock.patch("bot.kicklog.bans", return_value=[{"_id": "n1", "channel_slug": "c", "permanent": True, "createdAt": "2026-11-01T00:00:00Z"}]), \
                mock.patch("bot.panel.time.sleep"):
            out = panel.profile({"name": "notlu"})
        self.assertEqual((out["note"], out["user_id"]), ("hakaret", 91))
        self.assertEqual([(e["source"], e["kind"]) for e in out["events"]], [("bot", "ban"), ("kicklog", "ban")])  # arama bozukken de banlar gelir
        self.assertEqual(panel.log_page({"q": ["Notlu"]})[0]["user_note"], "hakaret")
        panel.note({"name": "notlu", "note": ""})
        self.assertIsNone(panel.log_page({"q": ["Notlu"]})[0]["user_note"])
        with self.assertRaises(ValueError):
            panel.note({"name": "a b", "note": "x"})

    def test_watchlist(self, llm, kick):
        db.import_messages([(f"w{i}", 95, "Takipli", f"mesaj {i}", False, float(i), None, None) for i in range(12)])
        for name in ("Takipli", "takipli", "Mesajsiz"):                    # aynı ad ikinci kez eklenmez
            archive.set_watched(name, True)
        out = panel.watchlist()
        self.assertEqual([(p["username"], len(p["messages"])) for p in out], [("Takipli", 10), ("Mesajsiz", 0)])
        self.assertEqual((out[0]["messages"][0]["content"], out[0]["messages"][0]["channel"]), ("mesaj 11", "test"))
        panel.ROUTES["/api/watchlist"]({"name": "@TAKIPLI", "on": False})
        self.assertEqual(archive.watchlist(), ["Mesajsiz"])
        archive.set_watched("Mesajsiz", False)

    def test_unnoted(self, llm, kick):
        for uid, name, rule, detail in [(1, "Elle", "mod", "Modcu attı"), (2, "Cross", "panel", "cross ban, kaynak: x"), (3, "Reklam", "bot", "bonus"),
                                        (4, "Reklam2", "panel", "cross ban (reklam botu), kaynak: x"), (5, "Takip", "takip", ""), (6, "Acilan", "mod", "")]:
            db.log(uid, name, rule, 0, "ban", detail, [{"id": "e", "user_id": uid, "username": name, "content": "kanıt"}])
            db.set_status(uid, "ban")
        db.clear_status(6)                                                 # banı açıldı
        self.assertEqual(sorted(p["username"] for p in panel.unnoted()), ["Cross", "Elle"])
        self.assertEqual(panel.unnoted_page()[0]["messages"], ["kanıt"])
        greet = "Selamlar reis, bugün yayın yine ateş ediyor, başarılar"
        for uid, name, text in [(11, "Selam1", greet), (12, "Selam2", greet), (13, "Kalip", "deneme bonus veriyoruz"), (14, "Bos1", ""), (15, "Bos26", ""), (16, "Kisa", "sa"),
                                (17, "Emote1", "[emote:1730759:emojiCool][emote:1730759:emojiCool]"), (18, "Emote2", "[emote:1730759:emojiCool][emote:1730759:emojiCool]")]:
            db.log(uid, name, "mod", 0, "ban", "", [])
            db.set_status(uid, "ban")
            if text:
                db.import_messages([(f"u{uid}", uid, name, text, False, 1.0, None, None)])
        with mock.patch.object(panel, "kick") as k:
            k.user_card.side_effect = lambda n: {"level": 1 if n == "Bos1" else 26, "created": 0}
            self.assertEqual(sorted(p["username"] for p in panel.unnoted_page()), ["Bos26", "Cross", "Elle", "Emote1", "Emote2", "Kisa"])
        self.assertEqual({archive.notes().get(n) for n in ("selam1", "selam2", "kalip", "bos1")}, {panel.AUTO_NOTE})
        for uid in (15, 16, 17, 18):
            db.clear_status(uid)
        panel.note({"name": "elle", "note": "hakaret"})
        self.assertEqual([p["username"] for p in panel.unnoted()], ["Cross"])
        archive._q("DELETE FROM notes")

    def test_profile(self, llm, kick):
        db.add_message("m1", 90, "Eski", "selam", False)
        db.mark_deleted("m1")                                              # botun gördüğü silme
        db.log(90, "Eski", "blacklist", 1, "delete", "küfür", [{"id": "m1", "user_id": 90, "username": "Eski", "content": "selam"}])
        msg = lambda mid, ch, gone=False: {"kick_message_id": mid, "sender": {"id": 90, "username": "Eski"}, "content": "x",
                                           "createdAt": "2026-12-01T10:00:00Z", "channel_slug": ch, "is_deleted": gone}
        search = {"success": True, "results": [msg("m1", "test"), msg("m2", "a", True)], "pagination": {"hasNext": False}}
        ban = {"_id": "b1", "channel_slug": "c", "banned_by": "KarsilamaBot", "permanent": False, "duration": 60, "ban_status": "expired", "createdAt": "2026-11-01T00:00:00Z"}
        with mock.patch("bot.kicklog._get", side_effect=[search, {"success": True, "bans": [ban], "totalPages": 1}, {"success": True, "stats": {"timeouts": 1}}]), \
                mock.patch("bot.kicklog.time.sleep"), mock.patch("bot.panel.time.sleep"):
            out = panel.profile({"name": "@eski"})
        self.assertEqual(out["user_id"], 90)
        self.assertEqual(sorted((m["id"], m["channel"], m["deleted"], m["source"]) for m in out["messages"]),
                         [("m1", "test", True, "bot"), ("m2", "a", True, "kicklog")])  # aynı mesaj bir kez, silinme iki kaynaktan
        self.assertEqual([(e["channel"], e["kind"], e.get("minutes"), e.get("ids")) for e in out["events"]],
                         [("test", "delete", None, ["m1"]), ("c", "timeout", 60, None)])  # botun kaydı ilgili mesajıyla
        with mock.patch("bot.kicklog._get", side_effect=RuntimeError("kicklog: kapalı")):
            again = panel.profile({"name": "eski"})                 # kicklog'a ulaşılamasa da arşivden gelir
        self.assertIn("m2", [m["id"] for m in again["messages"]])
        self.assertEqual([e["kind"] for e in again["events"] if e["source"] == "kicklog"], ["timeout"])
        with mock.patch("bot.kicklog._get") as get:
            local = panel.profile({"name": "eski", "local": True})      # yerel: kicklog'a hiç gidilmez
        get.assert_not_called()
        self.assertEqual(sorted(m["id"] for m in local["messages"]), ["m1", "m2"])
        self.assertEqual(len(local["events"]), 2)
        with mock.patch("bot.kicklog._get", return_value=search) as get:
            panel.profile({"name": "eski", "channel": "a", "before": 1000.0})
        self.assertEqual(get.call_args.args[1]["cursorTs"], 1005000)   # cezadan hemen öncesi aranır
        with self.assertRaises(ValueError):
            panel.profile({"name": "a b"})

    def test_chat_backfill(self, llm, kick):
        db.add_message("live", 5, "canli", "şimdi yazdım", False)
        msg = lambda mid, ts: {"kick_message_id": mid, "sender": {"id": 7, "username": "Eski", "color": "#fff", "badges": [{"type": "vip"}]},
                               "content": mid, "createdAt": ts, "channel_slug": "test"}
        page1 = {"success": True, "results": [msg("k2", "2026-12-01T10:00:02Z"), msg("k1", "2026-12-01T10:00:01Z")],
                 "pagination": {"hasNext": True, "nextCursor": {"ts": 1, "docId": "d"}}}
        page2 = {"success": True, "results": [msg("k1", "2026-12-01T10:00:01Z")], "pagination": {"hasNext": True, "nextCursor": {"ts": 0, "docId": "e"}}}
        with mock.patch("bot.kicklog._get", side_effect=[page1, page2]) as get, mock.patch("bot.panel.time.sleep"):
            self.assertEqual(panel.backfill({"ch": "test"}), {"added": 2})
        self.assertEqual(get.call_count, 2)                                # kayıtlı mesaja ulaşınca durdu
        first = db.feed(0)
        self.assertEqual([m["id"] for m in first["messages"]], ["k1", "k2", "live"])  # zamana göre
        self.assertEqual(json.loads(first["messages"][0]["identity"])["badges"], [{"type": "vip", "count": None}])
        db.add_message("live2", 5, "canli", "yeni", False)
        self.assertEqual([m["id"] for m in db.feed(first["max"])["messages"]], ["live2"])  # eklenen eskiler yeni sayılmaz

    def test_chatlog(self, llm, kick):
        with mock.patch("bot.db.time.time", side_effect=[100.0, 200.0, 300.0, 400.0]):
            for mid, name, text in (("a", "ali", "selam 100%"), ("b", "veli", "mod spam"), ("c", "Ali", "Mod niye"), ("d", "can", "gg")):
                db.add_message(mid, 1, name, text, False)
        ids = lambda rows: [m["id"] for m in rows]
        self.assertEqual(ids(panel.chatlog({"ch": ["test"], "id": ["c"], "before": ["1"], "after": ["2"]})["messages"]), ["b", "c", "d"])  # mesajın çevresi
        self.assertEqual(ids(panel.chatlog({"ch": ["test"], "at": ["250"], "before": ["5"], "after": ["0"]})["messages"]), ["a", "b"])
        r = panel.chatlog({"ch": ["test"], "q": ["mod"]})                 # arama: yeniden eskiye, harf büyüklüğü fark etmez
        self.assertEqual((ids(r["results"]), r["more"]), (["c", "b"], False))
        self.assertEqual(ids(panel.chatlog({"ch": ["test"], "user": ["@ali"]})["results"]), ["c", "a"])
        self.assertEqual(ids(panel.chatlog({"ch": ["test"], "q": ["mod"], "before": ["300"]})["results"]), ["b"])
        self.assertEqual(ids(panel.chatlog({"ch": ["test"], "q": ["0%"]})["results"]), ["a"])      # % harf olarak aranır
        self.assertEqual(ids(panel.chatlog({"ch": ["test"], "q": ["_"]})["results"]), [])
        with self.assertRaises(ValueError):
            panel.chatlog({"ch": ["yok"]})

    def test_removed_clip_setting(self, llm, kick):
        old = copy.deepcopy(TEST_CFG)
        old["clip"] = {"enabled": True, "default_seconds": 30}          # v1.0.24-25'te kaydedilmiş
        old["bots"]["follow_min_days"] = 180                            # v1.0.50-52'de kaydedilmiş
        self.assertNotIn("clip", validate(migrate(old)))

    def test_review_model_down(self, llm, kick):
        moderation.handle(event("selam", uid=40, mid="r1"))
        moderation.handle(event("@Modcu bak buraya", uid=41, mid="r2"))
        with mock.patch.object(llm_real, "ask", side_effect=OSError("bağlantı reddedildi")):
            llm_real.review("r2")                                        # Ollama kapalı: etiket kaybolmaz
        v = db.violations(1)[0]
        self.assertEqual((v["rule"], v["status"], v["user_id"]), ("etiket", "open", 41))
        self.assertIn("model hatası", v["detail"])

    def test_worker_keeps_order(self, llm, kick):
        import queue, bot.__main__ as main_mod
        seen = []
        work = queue.Queue()
        for i in range(5):
            work.put(("test", {"message_id": f"q{i}", "content": f"m{i}", "sender": {"user_id": 7, "username": "u7", "identity": None}}))
        with mock.patch.object(moderation, "handle", side_effect=lambda ev, stored: seen.append(ev["content"])):
            t = threading.Thread(target=main_mod._worker, args=(work,), daemon=True)
            t.start()
            for _ in range(100):
                if len(seen) == 5: break
                threading.Event().wait(0.02)
        self.assertEqual(seen, ["m0", "m1", "m2", "m3", "m4"])        # sırayla, hiçbiri atlanmadan

    def test_chat_loop_stores_before_queue(self, llm, kick):
        import bot.__main__ as main_mod
        from bot import listener
        m = {"id": "cl1", "content": "selam", "sender": {"id": 7, "username": "u7", "identity": None}}
        queued = []
        with mock.patch.object(listener, "messages", return_value=iter([("test", m), ("test", m)])), \
             mock.patch.object(main_mod, "_worker"), mock.patch("queue.Queue.put", lambda self, x: queued.append(x)):
            main_mod.chat_loop()
        self.assertEqual(db.recent(5, 7)[0]["content"], "selam")      # sıradaki işi beklemeden kaydedildi
        self.assertEqual([x[1]["message_id"] for x in queued], ["cl1"])  # ikinci kez gelen sıraya girmez

    def test_indexes_and_bot_deleted_count(self, llm, kick):
        names = [r["name"] for r in db._q("SELECT name FROM sqlite_master WHERE type='index'")]
        self.assertTrue({"messages_user", "violations_user"} <= set(names))
        db.log(77, "botcuk", "bot", 0, "ban", "kalıp", [])
        self.assertEqual({u["user_id"]: u["deleted"] for u in db.users(bots=True)}[77], 1)  # reklam botunun mesajı da silinmişti

    def test_save_drops_removed_channel(self, llm, kick):
        two = copy.deepcopy(TEST_CFG)
        two["channels"].append({"slug": "b", "chatroom_id": 2, "broadcaster_user_id": 2})
        bot.load_flat(two)
        flat = dict(CFG)
        flat["channels"] = flat["channels"][:1]
        bot.save(flat)
        self.assertEqual(set(bot._SETTINGS), {"", "test"})

    def test_migrate(self, llm, kick):
        old = {"blacklist": {"strikes_before_timeout": 3, "timeout_minutes": 10, "words": [
            {"word": "a", "anywhere": False, "targeted": False}, {"word": "b", "anywhere": True, "targeted": True}]}}
        words = validate(migrate(old))["blacklist"]["words"]
        self.assertEqual([(w["match"], w["action"], w["minutes"]) for w in words], [("variants", "standard", 0), ("anywhere", "standard", 0)])

    def test_notify(self, llm, kick):
        moderation.NOTES.clear()
        moderation.handle(event("selam @modcu", uid=3))  # etiket
        moderation.handle(event("yarrak", uid=4))           # bildirimli kelime
        moderation.handle(event("sen amk", uid=5))          # bildirimsiz kelime
        self.assertEqual([(n["kind"], n["user_id"]) for n in moderation.NOTES], [("etiket", 3), ("yasaklı kelime: yarrak", 4)])

    def test_caps_streak(self, llm, kick):
        for _ in range(4):
            moderation.handle(event("BAĞIRIYORUM"))
        moderation.handle(event("sakinim"))               # sayaç sıfırlanır
        for _ in range(4):
            moderation.handle(event("BAĞIRIYORUM"))
        kick.timeout.assert_not_called()
        moderation.handle(event("BAĞIRIYORUM"))
        kick.timeout.assert_called_once()
        kick.send.assert_called_once_with("@u7 bağırma")
        self.assertEqual(len(json.loads(db.violations(1)[0]["evidence"])), 5)

    def test_window(self, llm, kick):
        t = [1000.0]
        with mock.patch("time.time", lambda: t[0]):
            for _ in range(5):                                     # 2 dk arayla caps: timeout yok
                moderation.handle(event("BAĞIRIYORUM", uid=30)); t[0] += 120
            for _ in range(3):                                     # 6 dk arayla aynı mesaj: 5 dk penceresinde tek kalır, spam değil
                moderation.handle(event("tamamen farklı bir cümle", uid=31)); t[0] += 360
            kick.timeout.assert_not_called()
            for _ in range(3):
                moderation.handle(event("tamamen farklı bir cümle", uid=31)); t[0] += 10
            kick.timeout.assert_called_once()

    def test_spam(self, llm, kick):
        moderation.handle(event("bu akşam maç var mı", uid=20))
        moderation.handle(event("tamamen farklı bir cümle", uid=20))
        moderation.handle(event("tamamen farklı bir cümle", uid=20))
        moderation.handle(event("[emote:1:KEKW] [emote:1:KEKW]", uid=20))  # emote zinciri bozmaz, sayılmaz
        kick.timeout.assert_not_called()  # 2 tekrar henüz yetmez (3 mesaj gerekir)
        moderation.handle(event("tamamen farklı bir cümle", uid=20))
        kick.timeout.assert_called_once()
        kick.send.assert_called_once_with("@u20 spam yapma")
        for text in ("aynı cümle burada", "bambaşka bir şey yazdım", "aynı cümle burada"):
            moderation.handle(event(text, uid=23))
        self.assertEqual(kick.timeout.call_count, 1)
        moderation.handle(event("aynı cümle burada", uid=23))       # araya farklı mesaj girse de seri bozulmaz
        self.assertEqual(kick.timeout.call_count, 2)
        moderation.handle(event("aynı cümle burada", uid=23))       # cezadan önceki mesajlar tekrar sayılmaz
        self.assertEqual(kick.timeout.call_count, 2)
        for text in ("makaramı olsun gerçek mi", "Makaramı olsun gerçek mi abla :D", "makaramı olsun gerçek mi abla cvp alamadım"):
            moderation.handle(event(text, uid=24))                    # sona kelime eklemek benzerliği düşürmez
        self.assertEqual(kick.timeout.call_count, 3)
        kick.timeout.reset_mock()
        moderation.handle(event("selam", uid=21)); moderation.handle(event("selam", uid=21))  # kısa mesaj
        moderation.handle(event("tamamen farklı bir cümle", uid=22, badges=["moderator"]))
        moderation.handle(event("tamamen farklı bir cümle", uid=22, badges=["moderator"]))  # muaf
        kick.timeout.assert_not_called()

    def test_spam_gap(self, llm, kick):
        def chat(uid, *gaps):  # benzer mesaj, aralarında verilen sayıda başka mesaj
            moderation.handle(event("parça çok iyi ya", uid=uid))
            for n in gaps:
                for _ in range(n):
                    moderation.handle(event("[emote:1:KEKW]", uid=uid))
                moderation.handle(event("abla parça çok iyi yaaaa", uid=uid))
        chat(40, 11, 9)                      # araya 10'dan çok kendi mesajı girdi: ilk mesaj sayılmaz
        kick.timeout.assert_not_called()
        chat(41, 10, 10)                     # sınırda: hâlâ spam
        kick.timeout.assert_called_once()
        kick.timeout.reset_mock()
        with mock.patch.dict(moderation.CFG["spam"], repeat_count=20):
            chat(42, *[0] * 18)
            kick.timeout.assert_not_called()
            moderation.handle(event("parça çok iyi ya", uid=42))  # yüksek tekrar sayısı da çalışır
            kick.timeout.assert_called_once()

    def test_exempt_duplicate_mention(self, llm, kick):
        moderation.handle(event("yarrak", badges=["moderator"]))
        moderation.handle(event("yarrak", uid=1))          # yayın sahibi
        ev = event("yarrak", uid=12); ev["sender"]["username"] = "muafkisi"
        moderation.handle(ev)                              # muaf isim (büyük/küçük harf fark etmez)
        moderation.handle(event("yarrak", mid="same"))
        moderation.handle(event("yarrak", mid="same"))     # aynı olay iki kez gelirse tek sayılır
        self.assertEqual(kick.delete.call_count, 1)
        moderation.handle(event("@Modcu bakar mısın"))
        moderation.handle(event("@Modcu test", uid=1))   # kendi mesajı LLM'i tetiklemez
        for th in threading.enumerate():
            if th is not threading.current_thread() and th.name != "gecmis-tarama":
                th.join(5)
        llm.review.assert_called_once()

    def test_targeted_word(self, llm, kick):
        moderation.handle(event("amk bugün çok yoruldum", uid=8))
        rows = llm.targeted.call_args.args[2]              # model açık: karar modele gider, bot kendisi ceza kesmez
        self.assertEqual(rows[-1]["content"], "amk bugün çok yoruldum")
        CFG["llm"]["enabled"] = False
        moderation.handle(event("u8 senin ben amk", uid=9))  # model kapalı: incelemeye düşer
        self.assertEqual((db.open_count(), db.violations(1)[0]["rule"]), (1, "hedefli"))
        kick.delete.assert_not_called()

        CFG["llm"]["dry_run"] = False
        me = {"id": "x", "user_id": 9, "username": "u9", "content": "u8 senin ben amk"}
        with mock.patch.object(llm_real, "kick") as lk, mock.patch.object(llm_real, "ask") as ask:
            ask.return_value = {"hedef": "durum"}
            llm_real.targeted(me, "amk", rows)
            lk.delete.assert_not_called()
            ask.return_value = {"hedef": "kisi", "gerekce": "g"}
            llm_real.targeted(me, "amk", rows)
            lk.delete.assert_called_once_with("x")          # model yalnızca siler, ceza kararı panelde
            ask.side_effect = TimeoutError("zaman aşımı")   # model çökerse silme yok, incelemeye düşer
            llm_real.targeted(me, "amk", rows)
            lk.delete.assert_called_once()
            lk.timeout.assert_not_called()
            lk.ban.assert_not_called()
        self.assertEqual(db.open_count(), 3)
        self.assertEqual(db.violations(9, "done")[0]["action"], "serbest")  # serbest bıraktığı da kayıtta

    def test_teach(self, llm, kick):
        CFG["llm"]["dry_run"] = False
        me = {"id": "x", "user_id": 9, "username": "u9", "content": "u8 senin ben amk"}
        with mock.patch.object(llm_real, "kick") as lk, mock.patch.object(llm_real, "ask", return_value={"hedef": "durum"}) as ask:
            llm_real.targeted(me, "amk", [me])               # model kaçırdı
            with self.assertRaises(ValueError):
                panel.action({"id": db.violations(1)[0]["id"], "action": "teach", "label": "uydurma"})
            panel.action({"id": db.violations(1)[0]["id"], "action": "teach", "label": "kisi", "note": "isim + senin"})
            llm_real.targeted({**me, "id": "y", "content": "u7 senin ben amk"}, "amk", [me])
            self.assertIn('"u8 senin ben amk" -> {"gerekce": "isim + senin", "hedef": "kisi"}', ask.call_args.args[1])  # benzer örnek modele gider
            lk.delete.assert_not_called()
            llm_real.targeted({**me, "id": "z"}, "amk", [me])  # aynı mesaj: model sorulmadan öğretilen karar uygulanır
            self.assertEqual(ask.call_count, 2)
            lk.delete.assert_called_once_with("z")
        self.assertEqual(llm_real.similar("bambaşka cümle", db.examples()), [])

    def test_review_queue_and_panel_actions(self, llm, kick):
        CFG["llm"]["enabled"] = False
        moderation.handle(event("kötü bir şey", uid=8, mid="bad"))
        moderation.handle(event("@Modcu şuna bak", uid=9))
        llm.review.assert_not_called()
        self.assertEqual(db.open_count(), 1)
        item = panel.violations({"status": ["open"]})[0]
        self.assertEqual([m["id"] for m in item["evidence"]][0], "bad")

        with mock.patch.object(panel, "kick") as pk:
            panel.action({"id": item["id"], "action": "delete", "message_id": "bad"})
            panel.action({"id": item["id"], "action": "timeout", "user_id": 8, "minutes": 15})
            pk.delete.assert_called_once_with("bad")
            pk.timeout.assert_called_once_with(8, 15, "Panel")
            for bad in ({"action": "delete", "message_id": "baska"}, {"action": "ban", "user_id": 12345},
                        {"action": "timeout", "user_id": 8, "minutes": 99999}, {"action": "uydurma", "user_id": 8}):
                with self.assertRaises(ValueError, msg=str(bad)):
                    panel.action({"id": item["id"], **bad})
            pk.ban.assert_not_called()
        panel.action({"id": item["id"], "action": "close"})
        self.assertEqual(db.open_count(), 0)
        self.assertIn("15 dk timeout", db.violation(item["id"])["notes"])

    def test_command(self, llm, kick):
        moderation._last.clear()
        moderation.handle(event("!ABONE nasıl olunur", uid=8))
        kick.send.assert_called_once_with("@u8 abone olmak için link")
        moderation.handle(event("!abone", uid=9))               # bekleme süresi dolmadan ikinci cevap yok
        moderation.handle(event("!abonelik ne", uid=9))         # başka kelime
        self.assertEqual(kick.send.call_count, 1)
        moderation._last.clear()
        moderation.handle(event("bana !abone linki ver", uid=9))  # mesajın ortasında çalışmaz
        self.assertEqual(kick.send.call_count, 1)
        moderation.handle(event("!abone", uid=1, badges=["broadcaster"]))  # muaf kullanıcılar da kullanabilir
        self.assertEqual(kick.send.call_count, 2)

    def test_modules_off(self, llm, kick):
        kick.MINE = set()
        moderation._last.clear()
        for k in ("blacklist", "commands", "helpers"):
            CFG[k]["enabled"] = False
        moderation.handle(event("!abone", uid=8))
        moderation.handle(event("yarrak", uid=8, mid="k1"))
        moderation.handle({**event("!to", uid=3), "sender": {"user_id": 3, "username": "ali"}, "reply_to": {"id": "k1", "user_id": 8, "username": "u8"}})
        self.assertEqual((kick.send.call_count, kick.delete.call_count, kick.timeout.call_count), (0, 0, 0))
        CFG["blacklist"]["enabled"] = True
        CFG["blacklist"]["mod_strikes"] = False  # aynı kanalda başka bot: silmeleri sayılmaz
        for i in range(4):
            moderation.handle(event("selam", uid=9, mid=f"y{i}"))
            moderation.mod_event({"_event": "deleted", "message": {"id": f"y{i}"}})
        self.assertEqual((kick.timeout.call_count, kick.ban.call_count), (0, 0))

    def test_start_needs_chatroom(self, llm, kick):
        self.addCleanup(STATE.update, running=False)
        panel.run({"on": True})
        self.assertTrue(STATE["running"])
        CFG["channels"][0]["chatroom_id"] = 0                 # chat odası bağlanmamış kanal başlatılamaz
        with self.assertRaises(ValueError):
            panel.run({"on": True})
        panel.run({"on": False})
        self.assertFalse(STATE["running"])



class Dikkat(unittest.TestCase):
    def setUp(self):
        use_test_config(self)
        db.init(":memory:")
        tmp = pathlib.Path(tempfile.mkdtemp())
        for patch in (mock.patch.object(dikkat, "LABELS", tmp / "etiket.json"), mock.patch.object(dikkat, "SKIP", tmp / "istisna.txt"),
                      mock.patch.object(dikkat, "STATE", tmp / "durum.json"), mock.patch.object(dikkat, "_model", None), mock.patch.object(dikkat, "_pending", 0),
                      mock.patch.object(dikkat, "retrain"), mock.patch.object(dikkat, "_watch", {}), mock.patch.object(dikkat, "ALERTS", dikkat.collections.deque())):
            patch.start()
            self.addCleanup(patch.stop)

    def test_rules(self):
        dikkat.selftest()

    def test_config(self):
        self.assertEqual(validate(migrate({}))["dikkat"], {"enabled": False, "budget": 1, "risk": 50})   # eski ayar dosyası: kapalı başlar
        self.assertEqual(migrate({"dikkat": {"enabled": True, "budget": 2}})["dikkat"], {"enabled": True, "budget": 2, "risk": 50})  # risk'siz eski ayar
        for bad in ({"enabled": True, "budget": 0, "risk": 50}, {"enabled": True, "budget": 1, "risk": 0}):
            with self.assertRaises(ValueError):
                validate({**migrate({}), "dikkat": bad})

    def test_teach(self):
        db.add_message("m1", 5, "ali", "pc parası yavaştan çıkıyo", False)
        dikkat.teach("test", "m1", "0")
        self.assertEqual(json.loads(dikkat.LABELS.read_text()), [{"text": "pc parası yavaştan çıkıyo", "label": "0", "src": "test:panel", "by": "user", "ch": "test", "id": "m1"}])
        dikkat.retrain.assert_called_once()
        for mid, label in (("m1", "X"), ("yok", "0")):                       # bilinmeyen etiket, kanalda olmayan mesaj
            with self.assertRaises(ValueError):
                dikkat.teach("test", mid, label)

    def test_marks(self):
        for i in range(4):
            db.add_message(f"k{i}", 10 + i, f"u{i}", f"mesaj {i}", False)
        row = lambda i: {"id": f"k{i}", "user_id": 10 + i, "username": f"u{i}", "content": f"mesaj {i}"}
        db.log(10, "u0", "hedefli", 0, "inceleme", "x", [row(3), row(0)], "open")   # kanıtın son mesajı işaretlenir
        db.log(11, "u1", "bot", 0, "delete", "x (eski kullanıcı)", [row(1)], "open")
        db.log(12, "u2", "hedefli", 0, "serbest", "x", [row(2)])                    # modelin kararı: renk yok
        dikkat._add({"ch": "test", "message_id": "k3", "why": ["risk %80"]})
        dikkat._add({"ch": "test", "message_id": "k2", "card": "pile1"})             # kart: renk yok
        self.assertEqual(panel.feed({"ch": ["test"]})["marks"], {"k3": "dikkat", "k0": "hedefli", "k1": "bot"})
        with mock.patch("bot._write"):
            panel.ROUTES["/api/dikkat/risk"]({"ch": "test", "risk": 70})
            self.assertEqual(CFG["dikkat"]["risk"], 70)
            with self.assertRaises(ValueError):
                panel.ROUTES["/api/dikkat/risk"]({"ch": "test", "risk": 0})
        self.assertEqual(panel.channels_state()[0]["risk"], 70)

    def test_replay(self):
        w = "elma armut kiraz erik ayva incir dut nar kavun karpuz limon portakal".split()   # key() rakamları atar: metinler harfle ayrışsın
        texts = [f"{x} salak" for x in w] + [f"{x} nasilsin" for x in w]
        for i, t in enumerate(texts):
            db.add_message(f"r{i}", 10 + i, f"k{i}", t, False)
        for i, t in enumerate(texts):
            dikkat.teach("test", f"r{i}", "R" if "salak" in t else "0", train=False)
        dikkat.teach("test", "r0", "0", train=False)                                       # aynı metin: etiket değişir, çoğalmaz
        self.assertEqual(len(json.loads(dikkat.LABELS.read_text())), 24)
        dikkat.retrain.assert_not_called()
        self.assertEqual(dikkat.status()["pending"], 25)
        with mock.patch.object(dikkat.risk, "from_rows", wraps=dikkat.risk.from_rows) as fit:
            dikkat.train()
            dikkat._dirty = True; dikkat._train()
        self.assertEqual(dikkat.status()["pending"], 0)
        used = {r["text"] for r in fit.call_args.args[0]}
        self.assertTrue(used and not any(dikkat.is_test(t) for t in used))                  # test etiketleri eğitime girmez
        self.assertEqual(len(used), sum(not dikkat.is_test(t) for t in texts))
        self.assertIsNotNone(dikkat._model)
        v = dikkat.labels_view()
        self.assertEqual(len(v["labels"]), 24)
        self.assertTrue(all(l["before"] is None and l["now"] is not None for l in v["labels"]))
        self.assertEqual(sum(v["test"].values()), sum(dikkat.is_test(t) for t in texts))
        sid = v["labels"][1]["sid"]
        dikkat.relabel(sid, None)                                                         # Etiketlerim'den silinir
        dikkat.train(); dikkat._dirty = True; dikkat._train()
        v = dikkat.labels_view()
        self.assertEqual(len(v["labels"]), 23)
        self.assertTrue(all(l["before"] is not None for l in v["labels"]))                # elle eğitim: şimdiki puan 'önceki' olur
        rows = dikkat.scan(1e12, "", 3)                                                   # model taraması: yeniden eskiye
        self.assertEqual([r["id"] for r in rows], ["r23", "r22", "r21"])
        self.assertEqual([r["id"] for r in dikkat.scan(rows[-1]["at"], rows[-1]["id"], 1)], ["r20"])
        self.assertEqual(rows[0]["label"], "0")
        dikkat.reset()                                                                    # sıfırla: dosya yedeğe, model kalkar
        dikkat._dirty = True; dikkat._train()
        self.assertFalse(dikkat.LABELS.exists())
        self.assertEqual(len(list(dikkat.LABELS.parent.glob("etiket-yedek-*.json"))), 1)
        self.assertIsNone(dikkat._model)
        dikkat.teach("test", "r0", "R", train=False)                                      # tek sınıf: model kurulmaz
        dikkat._dirty = True; dikkat._train()
        self.assertIsNone(dikkat._model)
        self.assertIn("en az", dikkat.status()["info"])

    def test_ai_prompt(self):
        for i in range(12):
            db.add_message(f"a{i}", 20 + i, f"uzunisim{i}", f"mesaj {'abcdefghijkl'[i]} @uzunisim0 bak", False)
        dikkat.LABELS.write_text(json.dumps([{"text": "salak herif", "label": "R", "tur": "H"}, {"text": "selam millet", "label": "0"}]))
        items = [{"ch": "test", "message_id": f"a{i}"} for i in range(12)]
        t = panel.ai_prompt({"items": items})["text"]
        self.assertNotIn("uzunisim", t)                                                     # kullanıcı adları gizlenir
        self.assertIn("H | salak herif", t)
        self.assertTrue(t.rstrip().endswith("01-10: \n11-12:"))                              # 10'arlı cevap satırları
        panel.replay_marks({"items": [{"ch": "test", "message_id": "a0", "label": "0", "ai": "R"}]})
        row = [r for r in json.loads(dikkat.LABELS.read_text()) if r.get("id") == "a0"][0]
        self.assertEqual((row["label"], row["ai"], row["by"]), ("0", "R", "user"))         # senin kararın; yapay zekânın önerisi yanında
        self.assertEqual(dikkat.status()["pending"], 1)
        panel.replay_marks({"items": [{"ch": "test", "message_id": "a0", "label": "0", "ai": "R"}]})   # aynı paket ikinci kez
        self.assertEqual(dikkat.status()["pending"], 1)
        panel.replay_marks({"items": [{"ch": "test", "message_id": "a1", "label": "R", "tur": "YH", "ai": "HY"}]})
        row = [r for r in json.loads(dikkat.LABELS.read_text()) if r.get("id") == "a1"][0]
        self.assertEqual((row["tur"], row["ai"]), ("HY", "HY"))                             # tür sıralı saklanır
        dikkat.teach("test", "a1", "0", train=False)
        self.assertNotIn("tur", [r for r in json.loads(dikkat.LABELS.read_text()) if r.get("id") == "a1"][0])  # risksizde tür kalmaz
        with self.assertRaises(ValueError):
            dikkat.teach("test", "a2", "R", train=False, tur="X")
        self.assertEqual(dikkat.set_kinds({dikkat._sid("salak herif"): "Y"}), 0)          # türü olana dokunmaz
        dikkat.teach("test", "a3", "R", train=False)
        self.assertEqual(dikkat.set_kinds({dikkat._sid("mesaj d @uzunisim0 bak"): "S", dikkat._sid("selam millet"): "H"}), 1)  # risksize de dokunmaz

    def test_kind_heads(self):
        bad = {"H": ["salak herif sus", "aptal misin sen", "çöp adam"], "Y": ["ara onu hemen", "discordda dedi git", "oraya git abla"],
               "S": ["googlede bet yaz bonus", "bedava bonus site", "bonus var site yaz"]}
        rows = [{"text": t, "label": "R", "tur": k} for k, ts in bad.items() for t in ts * 3] + \
               [{"text": t, "label": "0"} for t in ["iyi yayınlar", "selam herkese", "çok güzel rol", "kolay gelsin", "nasılsın abla"] * 3]
        m = risk.heads(rows, dikkat.key)
        s = m.scores(risk.features("aptal herif", dikkat.key("aptal herif")[1]))
        self.assertEqual(max(s, key=s.get), "H")
        self.assertIsNone(risk.heads(rows[:9] + rows[-15:], dikkat.key))                  # bir türde etiket yoksa tek model

    def test_ceza(self):
        db.add_message("c1", 7, "ali", "sen bir salaksın", False)
        db.add_message("c2", 7, "ali", "[emote:1:x]", False)
        db.add_message("c3", 8, "veli", "silinen mesaj", False)
        db._con().execute("UPDATE messages SET at = 100 WHERE id IN ('c1','c2')")
        db._con().execute("UPDATE messages SET at = 150, deleted = 1 WHERE id = 'c3'")
        db.log(7, "ali", "mod", 0, "ban", "", [], at=110)
        db.add_message("c4", 7, "ali", "bandan sonra", False)                              # banın ardından yazılan sayılmaz
        db.log(9, "can", "panel", 0, "timeout", "", [{"id": "e1", "user_id": 9, "username": "can", "content": "kanıttaki mesaj"},
                                                     {"id": "e2", "user_id": 3, "username": "x", "content": "başkası"}], at=120)
        db.log(7, "ali", "odul", 0, "timeout", "", [], at=130)                            # ödül timeout'u ceza değil
        r = panel.ceza({"ch": ["test"], "kinds": ["ban,timeout,delete"], "n": ["10"]})
        self.assertEqual([(i["kind"], [m["content"] for m in i["messages"]]) for i in r["items"]],
                         [("delete", ["silinen mesaj"]), ("timeout", ["kanıttaki mesaj"]), ("ban", ["sen bir salaksın"])])
        self.assertEqual(r["counts"], {"ban": 1, "timeout": 1, "delete": 1})
        t = r["items"][1]
        p = panel.ai_prompt({"items": [{"ch": "test", "message_id": "e1", "vid": t["vid"], "username": "can"}]})["text"]
        self.assertIn("1. Kişi1: kanıttaki mesaj", p)                                    # kanıttaki mesaj da yapay zekâya sorulur
        t = r["items"][1]
        panel.replay_mark({"ch": "test", "message_id": "e1", "vid": t["vid"], "label": "R"})   # kanalda olmayan kanıt mesajı da etiketlenir
        self.assertEqual(json.loads(dikkat.LABELS.read_text())[0]["text"], "kanıttaki mesaj")
        r = panel.ceza({"ch": ["test"], "kinds": ["timeout"], "n": ["10"]})
        self.assertEqual((r["items"], r["skipped"], r["done"]), ([], 1, True))            # etiketli olan atlanır
        r = panel.ceza({"ch": ["test"], "kinds": ["ban,timeout"], "n": ["1"]})
        self.assertEqual(r["items"][0]["kind"], "ban")
        self.assertEqual(panel.ceza({"ch": ["test"], "kinds": ["ban"], "before": [str(r["before"])], "n": ["1"]})["items"], [])

    def test_feed(self):
        bad, good = ["ozzan çöpe otur", "salak ozzan sus"], ["bugün yayın güzel", "kolay gelsin herkese"]
        m = risk.Model().train([(risk.features(t, dikkat.key(t)[1]), y) for y, ts in ((1, bad), (0, good)) for t in ts * 20], lr=0.1, l2=0)
        ev = lambda i, t: {"message_id": f"d{i}", "content": t, "broadcaster": {"user_id": 1}, "sender": {"user_id": 10 + i, "username": f"k{i}", "identity": {"badges": []}}}
        with mock.patch.object(dikkat, "_model", m):
            dikkat.feed("test", ev(0, "salak ozzan sus"))            # kapalı: hiçbir şey yapmaz
            self.assertEqual(dikkat._watch, {})
            CFG["dikkat"] = {"enabled": True, "budget": 1, "risk": 50}
            with mock.patch.object(dikkat.threading, "Thread") as th:         # ilk mesaj kanal geçmişini okumayı başlatır
                dikkat.feed("test", ev(1, "salak ozzan sus"))
            self.assertEqual(dikkat._watch, {"test": "hazırlanıyor"})
            dikkat._build(*th.call_args.kwargs["args"])
            dikkat.feed("test", ev(2, "salak ozzan otur"))
            dikkat.feed("test", ev(3, "kolay gelsin herkese"))
        self.assertEqual([(a["message_id"], a["why"][0][:4]) for a in dikkat.alerts()], [("d2", "risk")])
        self.assertEqual(len(dikkat.alerts(10 ** 9)), 1)                     # bot yeniden başladı: sayfanın eski sayacı sıfırlanır

    def test_label_wins(self):
        bad = ["ozzan çöpe otur", "salak ozzan sus"]
        m = risk.Model().train([(risk.features(t, dikkat.key(t)[1]), y) for y, ts in ((1, bad), (0, ["kolay gelsin herkese"])) for t in ts * 20], lr=0.1, l2=0)
        dikkat.LABELS.write_text(json.dumps([{"text": "salak ozzan otur", "label": "0"}]))   # bu mesajı risksiz işaretledin
        ev = lambda i, t: {"message_id": f"d{i}", "content": t, "broadcaster": {"user_id": 1}, "sender": {"user_id": 10 + i, "username": f"k{i}", "identity": {"badges": []}}}
        CFG["dikkat"] = {"enabled": True, "budget": 1, "risk": 50}
        with mock.patch.object(dikkat, "_model", m), mock.patch.object(dikkat.threading, "Thread") as th:
            dikkat.feed("test", ev(1, "merhaba"))
            dikkat._build(*th.call_args.kwargs["args"])
            dikkat.feed("test", ev(2, "salak ozzan otur"))
        self.assertEqual(dikkat.alerts(), [])

    def test_balanced_fit(self):
        """Ceza incelemesi gibi çoğu riskli etiket: riskliyle kelime paylaşan risksiz etiket yine %50'nin altına düşer."""
        w = "elma armut kiraz erik ayva incir dut nar kavun karpuz limon portakal".split()
        rows = [{"text": f"al kizi kucagina {x} salak", "label": "R"} for x in w] + [{"text": f"{x} yavsak", "label": "R"} for x in w]
        rows += [{"text": "al kizi kucagina tezkin", "label": "0"}, {"text": "kolay gelsin herkese", "label": "0"}]
        m = risk.from_rows(rows, dikkat.key)
        s = lambda t: m.score(risk.features(t, dikkat.key(t)[1]))
        self.assertLess(s("al kizi kucagina tezkin"), 0.5)
        self.assertGreater(s("al kizi kucagina elma salak"), 0.5)


class Autostart(unittest.TestCase):
    @unittest.skipIf(__import__("os").name == "nt", "Linux masaüstü dosyası")
    def test_desktop_file(self):
        from bot import autostart
        with tempfile.TemporaryDirectory() as d, mock.patch.object(autostart, "DESKTOP", pathlib.Path(d) / "autostart" / "kick-bot.desktop"):
            self.assertFalse(autostart.enabled())
            autostart.set_enabled(True)
            self.assertIn("--no-browser", autostart.DESKTOP.read_text())
            autostart.set_enabled(False)
            self.assertFalse(autostart.enabled())



class Update(unittest.TestCase):
    def test_version_check(self):
        from bot import update
        self.assertTrue(update.newer("v1.0.10", "v1.0.9"))      # sayı olarak, yazı olarak değil
        self.assertFalse(update.newer("v1.0.33", "v1.0.33"))
        self.assertFalse(update.newer("v1.0.33", "geliştirme"))
        with mock.patch.object(update, "_get", return_value=b"v9.0.0\n"), mock.patch.object(update, "VERSION", "v1.0.0"), \
                mock.patch.object(update.sys, "frozen", True, create=True), mock.patch.dict(update.INFO):
            update.check()
            self.assertEqual((update.INFO["latest"], update.INFO["available"]), ("v9.0.0", True))

    def test_failed_download_keeps_app(self):
        from bot import update
        with tempfile.TemporaryDirectory() as d:
            exe = pathlib.Path(d) / "kick-bot"
            exe.write_bytes(b"eski")
            with mock.patch.object(update.sys, "executable", str(exe)), mock.patch.object(update, "_get", side_effect=OSError("bağlantı yok")), \
                    mock.patch.dict(update.INFO, latest="v9.0.0", available=True, busy=False):
                with self.assertRaises(RuntimeError):
                    update.install()
                self.assertFalse(update.INFO["busy"])
            self.assertEqual(exe.read_bytes(), b"eski")


if __name__ == "__main__":
    unittest.main()
