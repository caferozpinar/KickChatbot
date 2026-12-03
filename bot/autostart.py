"""Bilgisayar açılınca botu başlatma. Ayar dosyada değil işletim sisteminde durur:
Windows'ta kullanıcının Run kayıt anahtarı, Linux'ta ~/.config/autostart/kick-bot.desktop. Panel açılmaz (--no-browser)."""
import os, sys
from pathlib import Path

NAME = "kick-bot"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
DESKTOP = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart" / f"{NAME}.desktop"


def _command():
    """Bu uygulamayı yeniden başlatan komut: paketlenmişse kendi dosyası, kaynaktan çalışıyorsa python -m bot."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--no-browser"]
    return [sys.executable, "-m", "bot", "--no-browser"]


def enabled():
    if os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
                winreg.QueryValueEx(k, NAME)
            return True
        except OSError:
            return False
    return DESKTOP.exists()


def set_enabled(on):
    if os.name == "nt":
        import subprocess, winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, subprocess.list2cmdline(_command()))
            else:
                try:
                    winreg.DeleteValue(k, NAME)
                except FileNotFoundError:
                    pass
    elif on:
        DESKTOP.parent.mkdir(parents=True, exist_ok=True)
        src = "" if getattr(sys, "frozen", False) else f"Path={Path(__file__).resolve().parent.parent}\n"  # python -m bot repo klasöründe çalışmalı
        cmd = " ".join(f'"{a}"' if " " in a else a for a in _command())
        DESKTOP.write_text(f"[Desktop Entry]\nType=Application\nName={NAME}\nComment=Kick chat moderasyon botu\n"
                           f"Exec={cmd}\n{src}Terminal=false\nX-GNOME-Autostart-enabled=true\n", encoding="utf-8")
    else:
        DESKTOP.unlink(missing_ok=True)


def refresh():
    """Açıksa kaydı bu uygulamanın şimdiki yoluna göre yeniler (exe taşındıysa ya da yenisiyle değiştiyse eski yol kalmasın)."""
    if enabled():
        set_enabled(True)
