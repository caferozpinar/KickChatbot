"""Kendini güncelleme. Açılışta GitHub'daki son sürümün version.txt dosyası okunur (API değil, düz dosya: sınır ve bot
engeli yok). Yeni sürüm varsa panel sorar; onaylanırsa yeni dosya indirilir, çalışan dosyanın yerine konur ve uygulama
yeniden başlar. Yalnızca paketlenmiş uygulamada; kaynaktan çalışırken yalnızca son sürüm gösterilir."""
import os, subprocess, sys, threading, time, urllib.request
from pathlib import Path

from . import SSL, VERSION

REPO = "caferozpinar/KickChatbot"
ASSET = "kick-bot.exe" if os.name == "nt" else "kick-bot-linux"
INFO = {"latest": None, "available": False, "busy": False, "error": None}  # panel bunu gösterir


def _get(url, timeout=20):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "kick-bot"}), timeout=timeout, context=SSL) as r:
        return r.read()


def _num(v):
    return tuple(int(x) for x in v.strip().lstrip("v").split("."))


def newer(latest, current):
    try:
        return _num(latest) > _num(current)
    except ValueError:  # "geliştirme" gibi sürümsüz çalışma
        return False


def check():
    try:
        latest = _get(f"https://github.com/{REPO}/releases/latest/download/version.txt").decode().strip()
    except OSError as e:
        print(f"[güncelleme] son sürüm okunamadı: {e}", flush=True)
        return
    if latest != INFO["latest"] and getattr(sys, "frozen", False) and newer(latest, VERSION):
        print(f"[güncelleme] yeni sürüm var: {latest} (şu an {VERSION})", flush=True)
    INFO["latest"] = latest
    INFO["available"] = getattr(sys, "frozen", False) and newer(latest, VERSION)


def watch():
    """Açılışta ve sonra her 30 dakikada bir bakar: bot uzun süre açık kalsa da yeni sürüm görülür."""
    while True:
        check()
        time.sleep(1800)


def install():
    """Yeni sürümü indirip çalışan dosyanın yerine koyar ve yeniden başlatır. Hata olursa eski dosya yerinde kalır."""
    if not INFO["available"] or INFO["busy"]:
        raise ValueError("Yüklenecek yeni sürüm yok")
    INFO["busy"], INFO["error"] = True, None
    exe = Path(sys.executable)
    new, old = exe.with_name(exe.name + ".new"), exe.with_name(exe.name + ".old")
    try:
        data = _get(f"https://github.com/{REPO}/releases/download/{INFO['latest']}/{ASSET}", timeout=300)
        if len(data) < 5_000_000:  # yarım ya da hata sayfası
            raise OSError("indirilen dosya eksik görünüyor")
        new.write_bytes(data)
        new.chmod(0o755)
        old.unlink(missing_ok=True)
        exe.rename(old)  # çalışan dosya Windows'ta silinemez ama adı değiştirilebilir
        try:
            new.rename(exe)
        except OSError:
            old.rename(exe)  # yenisi konamadıysa eskisi geri gelir
            raise
    except OSError as e:
        INFO["busy"], INFO["error"] = False, str(e)
        new.unlink(missing_ok=True)
        raise RuntimeError(f"Güncelleme yapılamadı: {e}")
    threading.Thread(target=_restart, args=(exe,), daemon=True).start()


def _restart(exe):
    time.sleep(0.5)  # panel cevabı alsın
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")  # yeni süreç paketin geçici klasörünü baştan açsın
    if "LD_LIBRARY_PATH_ORIG" in env:
        env["LD_LIBRARY_PATH"] = env["LD_LIBRARY_PATH_ORIG"]
    else:
        env.pop("LD_LIBRARY_PATH", None)
    extra = {"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    subprocess.Popen([str(exe), "--no-browser", "--restarted"], env=env, close_fds=True, **extra)
    os._exit(0)


def cleanup():
    """Önceki güncellemeden kalan eski dosyayı siler (Windows'ta eski süreç kapanana kadar silinemeyebilir)."""
    if getattr(sys, "frozen", False):
        try:
            Path(sys.executable + ".old").unlink(missing_ok=True)
        except OSError:
            pass
