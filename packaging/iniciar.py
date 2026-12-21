import ctypes
import hashlib
import os
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP = "CodexControl"
STOP_FILE = ROOT / "dados" / "stop.request"
SESSION_URL = ROOT / "dados" / "session.url"

def open_panel():
    try:
        url = SESSION_URL.read_text(encoding="utf-8").strip()
    except OSError:
        return False
    if not url.startswith("http://127.0.0.1:8766/#"):
        return False
    webbrowser.open(url)
    return True

def server_alive():
    try:
        with socket.create_connection(("127.0.0.1", 8766), timeout=.35):
            return True
    except OSError:
        return False

def event(action, listen=False):
    from ctypes import wintypes as w
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    name = "Local\\" + APP + hashlib.sha256(str(ROOT).lower().encode()).hexdigest()[:16] + action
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
    while not stop.wait(.25):
        if STOP_FILE.exists():
            STOP_FILE.unlink(missing_ok=True)
            server.shutdown()
            break

def main():
    import winreg
    py = Path(sys.executable).with_name("pythonw.exe")
    if not py.exists():
        raise SystemExit("Python para Windows nao encontrado.")
    action = sys.argv[1] if len(sys.argv) > 1 else "open"
    env = dict(os.environ)
    env["CODEX_CONTROL_DATA"] = str(ROOT / "dados")
    cmd = [str(py), str(ROOT / "main.py")]
    if action in ("install", "remove"):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
            if action == "remove":
                try: winreg.DeleteValue(key, APP)
                except FileNotFoundError: pass
                print("Inicio automatico desativado.")
                return
            winreg.SetValueEx(key, APP, 0, winreg.REG_SZ, subprocess.list2cmdline(cmd))
            print("Inicio automatico ativado para este usuario.")
    if action == "stop":
        if server_alive():
            STOP_FILE.parent.mkdir(exist_ok=True)
            STOP_FILE.touch()
            print("Encerrando Codex Control.")
        else:
            STOP_FILE.unlink(missing_ok=True)
            print("Codex Control nao esta em execucao nesta pasta.")
        return
    if server_alive():
        if not open_panel():
            event("open")
        return
    (ROOT / "dados").mkdir(exist_ok=True)
    STOP_FILE.unlink(missing_ok=True)
    with open(ROOT / "dados" / "inicio.log", "w", encoding="utf-8") as log:
        process = subprocess.Popen(cmd, stdout=log, stderr=log, stdin=subprocess.DEVNULL, cwd=ROOT, env=env, creationflags=subprocess.CREATE_NO_WINDOW)
    for _ in range(80):
        if server_alive():
            for _ in range(20):
                if open_panel():
                    return
                time.sleep(.1)
            event("open")
            return
        if process.poll() is not None:
            break
        time.sleep(.15)
    raise SystemExit("Falha ao abrir. Confira dados/inicio.log.")

if __name__ == "__main__":
    main()
