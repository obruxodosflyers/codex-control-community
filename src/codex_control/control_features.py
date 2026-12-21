"""Security, account activation and Windows integration for Codex Control."""
from __future__ import annotations

import base64
import ctypes
import html
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from ctypes import wintypes
from pathlib import Path

PURPOSE = b"CodexControl.profile-auth.v1"
MAGIC = b"CodexControl-DPAPI-v1\0"
CODEX_APP_ID = r"OpenAI.Codex_2p2nqsd0c76g0!App"
SWITCH_LOCK = threading.Lock()


class DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]


def _blob(data: bytes):
    buf = ctypes.create_string_buffer(data)
    return DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte))), buf


def protect(data: bytes, purpose: bytes = PURPOSE) -> bytes:
    if os.name != "nt":
        return data
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    source, source_buf = _blob(data)
    entropy, entropy_buf = _blob(purpose)
    output = DATA_BLOB()
    if not crypt.CryptProtectData(ctypes.byref(source), "Codex Control", ctypes.byref(entropy), None, None, 1, ctypes.byref(output)):
        raise OSError(ctypes.get_last_error(), "Windows não conseguiu proteger as credenciais.")
    try:
        encrypted = ctypes.string_at(output.pbData, output.cbData)
    finally:
        kernel.LocalFree(output.pbData)
        del source_buf, entropy_buf
    wrapped = MAGIC + encrypted
    if unprotect(wrapped, purpose) != data:
        raise OSError("Verificação DPAPI falhou.")
    return wrapped


def unprotect(data: bytes, purpose: bytes = PURPOSE) -> bytes:
    if os.name != "nt" and not data.startswith(MAGIC):
        return data
    if not data.startswith(MAGIC):
        raise ValueError("Arquivo protegido inválido.")
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    source, source_buf = _blob(data[len(MAGIC):])
    entropy, entropy_buf = _blob(purpose)
    output = DATA_BLOB()
    if not crypt.CryptUnprotectData(ctypes.byref(source), None, ctypes.byref(entropy), None, None, 1, ctypes.byref(output)):
        raise OSError(ctypes.get_last_error(), "Credenciais pertencem a outro usuário do Windows ou foram corrompidas.")
    try:
        return ctypes.string_at(output.pbData, output.cbData)
    finally:
        kernel.LocalFree(output.pbData)
        del source_buf, entropy_buf


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp_name, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    finally:
        try:
            os.unlink(tmp_name)
        except FileNotFoundError:
            pass


def _checked(home: Path, name: str) -> Path:
    path = home / name
    if path.is_symlink() or path.resolve().parent != home.resolve():
        raise ValueError("Arquivo de autenticação redirecionado foi recusado.")
    return path


def seal_profile(home: Path) -> bool:
    plain, vault = _checked(home, "auth.json"), _checked(home, "auth.dpapi")
    if not plain.is_file():
        return vault.is_file()
    raw = plain.read_bytes()
    json.loads(raw)
    encrypted = protect(raw)
    atomic_write(vault, encrypted)
    if unprotect(vault.read_bytes()) != raw:
        raise OSError("A cópia protegida não foi verificada.")
    plain.unlink()
    return True


class ProfileAuthSession:
    def __init__(self, home: Path, signing_in: bool = False):
        self.home, self.signing_in, self.materialized = home, signing_in, False

    def __enter__(self):
        self.home.mkdir(parents=True, exist_ok=True)
        seal_profile(self.home)
        vault = _checked(self.home, "auth.dpapi")
        if vault.exists() and not self.signing_in:
            atomic_write(_checked(self.home, "auth.json"), unprotect(vault.read_bytes()))
            self.materialized = True
        return self

    def __exit__(self, *_):
        plain = _checked(self.home, "auth.json")
        if plain.exists():
            seal_profile(self.home)
        # Some Codex builds consume/remove the temporary auth.json after
        # loading it. The encrypted vault is the durable copy and must never
        # be removed merely because the temporary file disappeared.


def profile_auth(home: Path) -> bytes:
    seal_profile(home)
    vault = _checked(home, "auth.dpapi")
    if not vault.exists():
        raise FileNotFoundError("Perfil sem autenticação. Reconecte a conta.")
    raw = unprotect(vault.read_bytes())
    json.loads(raw)
    return raw


def _auth_account_id(raw: bytes) -> str | None:
    try:
        tokens = json.loads(raw).get("tokens")
        value = tokens.get("account_id") if isinstance(tokens, dict) else None
        return value.strip() if isinstance(value, str) and value.strip() else None
    except (AttributeError, json.JSONDecodeError, UnicodeDecodeError):
        return None


def shared_codex_home() -> Path:
    return Path(os.environ.get("USERPROFILE", str(Path.home()))) / ".codex"


def shared_account_id() -> str | None:
    path = shared_codex_home() / "auth.json"
    try:
        return _auth_account_id(path.read_bytes())
    except OSError:
        return None


def profile_account_id(home: Path) -> str | None:
    try:
        return _auth_account_id(profile_auth(home))
    except (OSError, ValueError):
        return None


def _process_paths() -> list[tuple[int, str]]:
    script = "Get-Process ChatGPT,Codex -ErrorAction SilentlyContinue | ForEach-Object { try { \"$($_.Id)|$($_.Path)\" } catch {} }"
    result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], check=False, capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=10)
    found = []
    for line in result.stdout.splitlines():
        pid, sep, path = line.partition("|")
        if sep and pid.isdigit() and "\\windowsapps\\openai.codex_" in path.replace("/", "\\").casefold():
            found.append((int(pid), path))
    return found


def desktop_running() -> bool:
    return bool(_process_paths())


def stop_desktop(timeout: float = 25.0) -> None:
    deadline = time.monotonic() + timeout
    force_at = time.monotonic() + 1.0
    while True:
        found = _process_paths()
        if not found:
            return
        force = time.monotonic() >= force_at
        for pid, _ in found:
            command = ["taskkill.exe"]
            if force:
                command.append("/F")
            # Never use /T here: the monitor may have been launched from the
            # Codex Desktop process tree and would terminate itself mid-switch.
            command.extend(["/PID", str(pid)])
            subprocess.run(command, check=False, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if time.monotonic() >= deadline:
            raise RuntimeError("O Codex Desktop não encerrou; a troca foi cancelada.")
        time.sleep(.25)


def launch_desktop() -> None:
    subprocess.Popen([os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "explorer.exe"), rf"shell:AppsFolder\{CODEX_APP_ID}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def ensure_file_auth(home: Path) -> None:
    config = home / "config.toml"
    text = config.read_text(encoding="utf-8-sig", errors="replace") if config.exists() else ""
    line = 'cli_auth_credentials_store = "file"'
    if re.search(r"(?m)^\s*cli_auth_credentials_store\s*=", text):
        text = re.sub(r"(?m)^\s*cli_auth_credentials_store\s*=.*$", line, text, count=1)
    else:
        text = line + "\n" + text
    atomic_write(config, text.encode("utf-8"))


def switch_profile(profile_home: Path, recovery_file: Path, previous_profile_home: Path | None = None) -> dict:
    if not SWITCH_LOCK.acquire(blocking=False):
        raise RuntimeError("Outra troca de conta está em andamento.")
    shared = shared_codex_home()
    shared.mkdir(parents=True, exist_ok=True)
    was_running = desktop_running()
    previous_auth = (shared / "auth.json").read_bytes() if (shared / "auth.json").exists() else None
    previous_config = (shared / "config.toml").read_bytes() if (shared / "config.toml").exists() else None
    recovery = protect(json.dumps({"auth": base64.b64encode(previous_auth).decode() if previous_auth else None, "config": base64.b64encode(previous_config).decode() if previous_config else None, "desktop": was_running}).encode(), b"CodexControl.switch-recovery.v1")
    atomic_write(recovery_file, recovery)
    try:
        if was_running:
            stop_desktop()
        if previous_profile_home and previous_auth:
            saved_auth = profile_auth(previous_profile_home)
            previous_id, saved_id = _auth_account_id(previous_auth), _auth_account_id(saved_auth)
            if previous_id and previous_id == saved_id:
                atomic_write(previous_profile_home / "auth.dpapi", protect(previous_auth))
                (previous_profile_home / "auth.json").unlink(missing_ok=True)
        atomic_write(shared / "auth.json", profile_auth(profile_home))
        ensure_file_auth(shared)
        if was_running:
            launch_desktop()
        recovery_file.unlink(missing_ok=True)
        return {"desktop_restarted": was_running}
    except Exception:
        if previous_auth is None:
            (shared / "auth.json").unlink(missing_ok=True)
        else:
            atomic_write(shared / "auth.json", previous_auth)
        if previous_config is None:
            (shared / "config.toml").unlink(missing_ok=True)
        else:
            atomic_write(shared / "config.toml", previous_config)
        if was_running and not desktop_running():
            launch_desktop()
        raise
    finally:
        SWITCH_LOCK.release()


def recover_switch(recovery_file: Path) -> bool:
    if not recovery_file.exists():
        return False
    data = json.loads(unprotect(recovery_file.read_bytes(), b"CodexControl.switch-recovery.v1"))
    shared = shared_codex_home()
    for name in ("auth", "config"):
        path = shared / ("auth.json" if name == "auth" else "config.toml")
        raw = base64.b64decode(data[name]) if data.get(name) else None
        if raw is None:
            path.unlink(missing_ok=True)
        else:
            atomic_write(path, raw)
    if data.get("desktop") and not desktop_running():
        launch_desktop()
    recovery_file.unlink(missing_ok=True)
    return True


def notify(title: str, message: str) -> None:
    title_xml, message_xml = html.escape(title[:80]), html.escape(message[:240])
    xml = f'<toast><visual><binding template="ToastGeneric"><text>{title_xml}</text><text>{message_xml}</text></binding></visual></toast>'
    encoded = base64.b64encode(xml.encode("utf-8")).decode()
    script = "$x=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('" + encoded + "'));[Windows.Data.Xml.Dom.XmlDocument,Windows.Data.Xml.Dom.XmlDocument,ContentType=WindowsRuntime]>$null;$d=New-Object Windows.Data.Xml.Dom.XmlDocument;$d.LoadXml($x);[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Codex Control').Show([Windows.UI.Notifications.ToastNotification]::new($d))"
    try:
        subprocess.Popen(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError:
        pass


def open_conversation(thread_id: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", thread_id) or thread_id.lower() == "new":
        raise ValueError("Identificador de conversa inválido.")
    os.startfile(f"codex://threads/{thread_id}")
