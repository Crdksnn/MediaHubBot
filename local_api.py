"""Optional managed macOS Telegram Bot API. No credentials in arguments or logs."""
from contextlib import contextmanager
from pathlib import Path
import getpass
import logging
import os
import plistlib
import re
import subprocess
import sys
import time

import httpx

ROOT = Path(__file__).resolve().parent
HOME = ROOT / ".local-api"
SERVER = HOME / "telegram-bot-api"
CONFIG = HOME / "credentials"
ACTIVE = HOME / "enabled"
PORT = 18081
URL = f"http://127.0.0.1:{PORT}"


def validate(ident, secret):
    if not re.fullmatch(r"[1-9][0-9]{0,9}", ident) or int(ident) >= 2**31 or not re.fullmatch(
            r"[a-fA-F0-9]{32}", secret):
        raise SystemExit("API bilgileri geçersiz.")


def credentials():
    if CONFIG.stat().st_mode & 0o077:
        raise SystemExit("Yerel API ayarının izinleri 600 olmalı.")
    ident, secret = CONFIG.read_text().splitlines()
    validate(ident, secret)
    return {"TELEGRAM_API_ID": ident, "TELEGRAM_API_HASH": secret}


def owns_port(pid):
    result = subprocess.run(
        ["/usr/sbin/lsof", "-nP", "-a", "-p", str(pid), f"-iTCP:{PORT}", "-sTCP:LISTEN", "-Fn"],
        capture_output=True, text=True, timeout=5)
    return result.returncode == 0 and f"n127.0.0.1:{PORT}" in result.stdout.splitlines()


@contextmanager
def server():
    state = HOME / "state"
    state.mkdir(mode=0o700, exist_ok=True)
    env = {"PATH": os.defpath, "HOME": str(Path.home()), **credentials()}
    child = subprocess.Popen(
        [str(SERVER), "--local", "--http-ip-address=127.0.0.1", f"--http-port={PORT}",
         "--dir=.", "--temp-dir=.", "--verbosity=0"],
        env=env, cwd=state, umask=0o077, stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            if child.poll() is not None:
                break
            if owns_port(child.pid) and child.poll() is None:
                yield child
                return
            time.sleep(0.25)
        raise SystemExit("Yerel sunucu açılamadı. 18081 portunu ve API bilgilerini kontrol et.")
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=30)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


def logout(token, local):
    origin = URL if local else "https://api.telegram.org"
    with httpx.Client(trust_env=False, follow_redirects=False, timeout=30) as client:
        response = client.post(f"{origin}/bot{token}/logOut")
        if response.status_code != 200 or response.json().get("result") is not True:
            raise SystemExit("Telegram geçişi onaylamadı. Önceki ayar korunuyor.")


def switch(local):
    import bot
    from scripts import service
    path = service.plist_path()
    if not path.is_file() or plistlib.loads(path.read_bytes()).get("WorkingDirectory") != str(ROOT):
        raise SystemExit("Bu klasöre ait Mac otomatik başlatma servisi bulunamadı.")
    if not bot.PAUSED.exists():
        raise SystemExit("Önce Telegram'da /stop gönder ve uyku yanıtını bekle.")
    token = bot.configured_app().bot.token
    service.unload()
    try:
        with bot.only_copy(token), server() as child:
            if child.poll() is not None:
                raise SystemExit("Yerel sunucu durdu.")
            logout(token, local=not local)
            if local:
                ACTIVE.touch(mode=0o600)
            else:
                ACTIVE.unlink()
    finally:
        if service.launchctl("bootstrap", f"gui/{os.getuid()}", str(path)).returncode:
            raise SystemExit("Servis başlayamadı. .venv/bin/python scripts/service.py install çalıştır.")
    print("Servis yeniden başlatıldı. Telegram'dan /restart ve ardından /status gönder.")


def main():
    logging.disable(logging.CRITICAL)
    if sys.platform != "darwin" or not sys.stdin.isatty():
        raise SystemExit("Mac Terminal üzerinden çalıştır.")
    os.umask(0o077)
    if not SERVER.is_file():
        raise SystemExit("Önce .local-api/telegram-bot-api dosyasını kur.")
    local = not ACTIVE.exists()
    if local:
        print("https://my.telegram.org → API development tools. Bilgiler yalnızca bu Mac'e kaydedilir.")
        ident = getpass.getpass("api_id (gizli): ").strip()
        secret = getpass.getpass("api_hash (gizli): ").strip()
        validate(ident, secret)
        print("Yerel API'ye geçilecek. Buluta dönüş için Telegram 10 dakika bekletebilir.")
    else:
        print("Yerel sunucudan çıkılıp 45 MB bulut moduna dönülecek. Geçişten sonra 10 dakika bekle.")
    if input("Devam etmek için evet yaz: ").strip() != "evet":
        return
    if local:
        temp = HOME / "credentials.new"
        with temp.open("x") as file:
            file.write(f"{ident}\n{secret}\n")
        temp.replace(CONFIG)
        with server():
            print("Yerel sunucu yalnızca bu Mac'te dinliyor. Telegram oturumu henüz doğrulanmadı.")
    switch(local)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, httpx.HTTPError, subprocess.SubprocessError):
        raise SystemExit("Geçiş doğrulanamadı. Bağlantıyı, ayarları ve servis durumunu kontrol et.") from None
