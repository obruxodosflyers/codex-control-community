"""Privacy-preserving aggregate token reader for local Codex session logs."""
import hashlib
import json
import time
from pathlib import Path

SCAN_TTL = 300
MAX_AGE_DAYS = 90
MAX_FILES = 300
_MEMORY = {"stamp": 0.0, "root": "", "totals": {}}


def account_key(value):
    if not isinstance(value, str) or not value.strip():
        return None
    return hashlib.sha256(value.strip().encode()).hexdigest()


def _number(value):
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0 else None


def read_session(path):
    creator, maximum = None, 0
    with Path(path).open("r", encoding="utf-8", errors="replace") as stream:
        for line in stream:
            if '"session_meta"' in line and creator is None:
                try:
                    item = json.loads(line)
                    if item.get("type") == "session_meta":
                        creator = account_key((item.get("payload") or {}).get("creator_account_id"))
                except (ValueError, TypeError):
                    pass
            elif '"token_usage_record"' in line:
                try:
                    item = json.loads(line)
                    if item.get("type") != "token_usage_record":
                        continue
                    usage = (item.get("payload") or {}).get("thread_token_usage") or {}
                    total = _number(usage.get("total_tokens"))
                    if total is not None:
                        maximum = max(maximum, total)
                except (ValueError, TypeError):
                    pass
    return {"account": creator, "tokens": maximum} if creator and maximum else None


def scan(root, cache_path=None, now=None):
    now = time.time() if now is None else now
    root = Path(root)
    if not root.is_dir():
        return {}
    root_id = str(root.resolve())
    if _MEMORY["root"] == root_id and now - _MEMORY["stamp"] < SCAN_TTL:
        return dict(_MEMORY["totals"])
    cutoff = now - MAX_AGE_DAYS * 86400
    files = []
    for path in root.rglob("*.jsonl"):
        try:
            stat = path.stat()
            if stat.st_mtime >= cutoff:
                files.append((stat.st_mtime, path, stat))
        except OSError:
            continue
    files.sort(reverse=True, key=lambda row: row[0])
    cache, updated, totals = {}, {}, {}
    cache_path = Path(cache_path) if cache_path else None
    if cache_path and cache_path.is_file():
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8")).get("files", {})
        except (OSError, ValueError, TypeError):
            cache = {}
    for _, path, stat in files[:MAX_FILES]:
        key = hashlib.sha256(str(path.resolve()).encode()).hexdigest()
        version = f"{stat.st_mtime_ns}:{stat.st_size}"
        entry = cache.get(key) if isinstance(cache.get(key), dict) else None
        if not entry or entry.get("version") != version:
            result = read_session(path)
            entry = {"version": version, "account": result.get("account") if result else None,
                     "tokens": result.get("tokens", 0) if result else 0}
        updated[key] = entry
        if entry.get("account") and _number(entry.get("tokens")):
            totals[entry["account"]] = totals.get(entry["account"], 0) + int(entry["tokens"])
    if cache_path:
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = cache_path.with_suffix(".tmp")
            temporary.write_text(json.dumps({"version": 1, "files": updated}, separators=(",", ":")), encoding="utf-8")
            temporary.replace(cache_path)
        except OSError:
            pass
    _MEMORY.update({"stamp": now, "root": root_id, "totals": totals})
    return dict(totals)
