"""Serve a sanitized Codex Control preview for public screenshots."""

import importlib
import json
import os
import sqlite3
import tempfile
import threading
import time
import uuid
from pathlib import Path

preview_data = Path(tempfile.mkdtemp(prefix="codex-control-preview-"))
os.environ["CODEX_CONTROL_DATA"] = str(preview_data)
os.environ["CODEX_CONTROL_PORT"] = "8767"

main = importlib.import_module("codex_control.main")


def sample(name, email, plan, five_hour, weekly, tokens, active=False):
    profile_id = str(uuid.uuid4())
    scope = "workspace" if plan == "team" else "personal"
    workspace = str(uuid.uuid4())
    data = {
        "email": email,
        "plan": plan,
        "workspace": workspace,
        "has_map": True,
        "buckets": [{
            "id": "codex",
            "name": "Codex",
            "windows": [
                {"slot": "secondary", "used": 100 - five_hour, "minutes": 300, "reset": time.time() + 3 * 3600},
                {"slot": "primary", "used": 100 - weekly, "minutes": 10080, "reset": time.time() + 5 * 86400},
            ],
            "reached": None,
        }],
        "usage": {"lifetime_tokens": tokens, "daily": [{"date": time.strftime("%Y-%m-%d"), "tokens": tokens // 20}]},
        "contexts": [{"account_id": workspace, "kind": scope, "name": "Studio Workspace" if scope == "workspace" else "Pessoal", "selected": True}],
    }
    with sqlite3.connect(main.DB) as connection:
        connection.execute(
            "INSERT INTO profiles(id,name,created,scope,name_mode,identity_email,identity_plan,identity_workspace) VALUES(?,?,?,?,?,?,?,?)",
            (profile_id, name, time.time(), scope, "manual", email, plan, workspace),
        )
        connection.execute("INSERT INTO samples VALUES(?,?,?)", (profile_id, time.time(), json.dumps(data)))
    main.RUNTIME[profile_id] = {"busy": False, "status": "Atualizada", "finished": time.time(), "failures": 0}
    if active:
        main.write("INSERT OR REPLACE INTO settings(key,value) VALUES('active_profile',?)", (profile_id,))


def run():
    main.init_db()
    main.CLI = ["preview"]
    main.write("INSERT OR REPLACE INTO settings(key,value) VALUES('threshold','5')")
    sample("Studio Principal", "studio@example.com", "team", 78, 91, 24_800_000, True)
    sample("Produção", "producao@example.com", "plus", 64, 83, 11_300_000)
    sample("Criação", "criacao@example.com", "team", 42, 76, 8_700_000)
    sample("Render", "render@example.com", "plus", 18, 67, 6_200_000)
    server = main.ThreadingHTTPServer(("127.0.0.1", main.PORT), main.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{main.PORT}/#{main.TOKEN}"
    print(url, flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    run()
