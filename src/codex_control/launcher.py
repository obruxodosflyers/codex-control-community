import ctypes
import hashlib
import os
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

APP = "CodexControl"


def data_dir():
    return Path(os.environ.get("CODEX_CONTROL_DATA") or (Path(os.environ.get("LOCALAPPDATA", Path.home())) / "CodexControl"))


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
    if os.name != "nt":
        return
    kernel = ctypes.windll.kernel32
    show, quit_event = event("open", True), event("stop", True)
    try:
        while not stop.wait(0.25):
            if kernel.WaitForSingleObject(show, 0) == 0:
                webbrowser.open(url)
            if kernel.WaitForSingleObject(quit_event, 0) == 0:
                server.shutdown()
                break
    finally:
        kernel.CloseHandle(show)
        kernel.CloseHandle(quit_event)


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
    if event("open"):
        return
    folder = data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    log = open(folder / "inicio.log", "w", encoding="utf-8")
    process = subprocess.Popen(command("serve"), stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                               creationflags=subprocess.CREATE_NO_WINDOW)
    for _ in range(100):
        if event("open"):
            return
        if process.poll() is not None:
            break
        time.sleep(0.15)
    raise SystemExit(f"Falha ao abrir. Consulte {folder / 'inicio.log'}")
