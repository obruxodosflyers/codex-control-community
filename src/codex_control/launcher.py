import ctypes
import hashlib
import os
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen

APP = "CodexControl"


def port():
    return int(os.environ.get("CODEX_CONTROL_PORT", "8766"))


def server_alive():
    try:
        with socket.create_connection(("127.0.0.1", port()), timeout=0.35):
            return True
    except OSError:
        return False


def data_dir():
    return Path(os.environ.get("CODEX_CONTROL_DATA") or (Path(os.environ.get("LOCALAPPDATA", Path.home())) / "CodexControl"))


def current_session_url():
    try:
        return (data_dir() / "session.url").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def session_is_live(url):
    try:
        parsed = urlparse(url)
        if (parsed.scheme != "http" or parsed.hostname != "127.0.0.1"
                or parsed.port != port() or parsed.path not in ("", "/") or not parsed.fragment):
            return False
        request = Request(
            f"http://127.0.0.1:{port()}/api/state",
            headers={"X-Control-Key": parsed.fragment},
        )
        with urlopen(request, timeout=0.75) as response:
            return response.status == 200
    except (OSError, ValueError):
        return False


def open_panel():
    url = current_session_url()
    if not session_is_live(url):
        return False
    webbrowser.open(url)
    return True


def event(action, listen=False):
    if os.name != "nt":
        return None if listen else False
    from ctypes import wintypes as w
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    identity = APP + str(data_dir().resolve()).casefold()
    name = "Local\\" + APP + hashlib.sha256(identity.encode()).hexdigest()[:16] + action
    kernel.CreateEventW.argtypes = [w.LPVOID, w.BOOL, w.BOOL, w.LPCWSTR]
    kernel.CreateEventW.restype = w.HANDLE
    kernel.OpenEventW.argtypes = [w.DWORD, w.BOOL, w.LPCWSTR]
    kernel.OpenEventW.restype = w.HANDLE
    if listen:
        return w.HANDLE(kernel.CreateEventW(None, False, False, name))
    handle = w.HANDLE(kernel.OpenEventW(2, False, name))
    if not handle:
        return False
    done = kernel.SetEvent(handle)
    kernel.CloseHandle(handle)
    return bool(done)


def listen(url, server, stop):
    stop_file = data_dir() / "stop.request"
    while not stop.wait(0.25):
        if stop_file.exists():
            stop_file.unlink(missing_ok=True)
            server.shutdown()
            break


def command(action):
    if getattr(sys, "frozen", False):
        return [sys.executable, action]
    return [sys.executable, "-m", "codex_control", action]


def main(action="open"):
    if os.name != "nt":
        raise SystemExit("A versão beta oferece suporte somente ao Windows.")
    if action == "stop":
        print("Encerrando Codex Control." if event("stop") else "Codex Control não está em execução.")
        return
    if action in ("install", "remove"):
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
            if action == "remove":
                try:
                    winreg.DeleteValue(key, APP)
                except FileNotFoundError:
                    pass
                print("Início automático desativado.")
                return
            winreg.SetValueEx(key, APP, 0, winreg.REG_SZ, subprocess.list2cmdline(command("open")))
            print("Início automático ativado.")
            return
    if server_alive():
        if not open_panel():
            raise SystemExit("A porta do Codex Control está ocupada por outra instância ou sessão inválida. Encerre a instância antiga e tente novamente.")
        return
    folder = data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    log = open(folder / "inicio.log", "w", encoding="utf-8")
    process = subprocess.Popen(command("serve"), stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                               creationflags=subprocess.CREATE_NO_WINDOW)
    for _ in range(100):
        if server_alive():
            for _ in range(20):
                if open_panel():
                    return
                time.sleep(0.1)
            raise SystemExit("O painel iniciou, mas não publicou uma sessão válida.")
        if process.poll() is not None:
            break
        time.sleep(0.15)
    raise SystemExit(f"Falha ao abrir. Consulte {folder / 'inicio.log'}")
