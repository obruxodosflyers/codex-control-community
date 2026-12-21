"""Codex Control -- local, read-only quota monitor (Python 3.10+)."""
import atexit
import json
import os
import queue
import secrets
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from contextlib import nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

try:
    from . import control_features as features
    from .impact import estimate_impact, sanitize_usage
    from .local_usage import account_key
    from .local_usage import scan as scan_local_usage
except ImportError:  # Compatibilidade com a instalação portátil antiga.
    import control_features as features
    from impact import estimate_impact, sanitize_usage
    from local_usage import account_key
    from local_usage import scan as scan_local_usage

BASE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("CODEX_CONTROL_DATA") or (Path(os.environ.get("LOCALAPPDATA", Path.home())) / "CodexControl"))
DB = DATA / "monitor.sqlite3"
TOKEN = secrets.token_urlsafe(32)
INTERVAL = 10
MAX_WAIT = 15
PORT = int(os.environ.get("CODEX_CONTROL_PORT", "8766"))
LOCK = threading.RLock()
BUSY = set()
PENDING = {}
RUNTIME = {}
WORK = queue.PriorityQueue()
LOGIN_WORK = queue.Queue()
STOP = threading.Event()
PROCESSES = set()
ALLOWED = {"initialize", "account/read", "account/rateLimits/read", "account/usage/read",
           "account/login/start", "account/login/cancel", "account/logout",
           "accountSession/list", "accountSession/switch",
           "thread/list", "thread/read", "thread/turns/list"}
CLI = None
RECOVERY = DATA / "switch.recovery.dpapi"
SESSION_URL = DATA / "session.url"
CONTINUATIONS = {}
USAGE_CACHE = {}
LOCAL_ACCOUNT_KEYS = {}
CONTEXT_TARGETS = {}
CONTINUE_PROMPT = ("Continue o trabalho anteriormente solicitado a partir do estado atual. "
                   "Preserve objetivo, instruções, permissões e orçamento existentes. "
                   "Não repita trabalho concluído. Se já terminou ou precisar do usuário, informe e pare.")

def codex_command():
    # Prefer the real executable; npm installations may expose a .cmd shim.
    for name in ("codex.exe", "codex", "codex.cmd"):
        path = shutil.which(name)
        if path:
            p = Path(path)
            if os.name == "nt" and p.suffix.lower() in (".cmd", ".bat"):
                return [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", str(p)]
            return [str(p)]
    return None

def init_db():
    DATA.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS profiles(id TEXT PRIMARY KEY, name TEXT NOT NULL, created REAL, scope TEXT NOT NULL DEFAULT 'personal', name_mode TEXT NOT NULL DEFAULT 'auto', identity_email TEXT NOT NULL DEFAULT '', identity_plan TEXT NOT NULL DEFAULT '', identity_workspace TEXT NOT NULL DEFAULT '');
        CREATE TABLE IF NOT EXISTS samples(profile_id TEXT NOT NULL, stamp REAL NOT NULL, data TEXT NOT NULL,
            PRIMARY KEY(profile_id, stamp));
        CREATE INDEX IF NOT EXISTS sample_profile_stamp ON samples(profile_id,stamp);
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS activity(id INTEGER PRIMARY KEY AUTOINCREMENT, stamp REAL NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS archived_accounts(id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL DEFAULT '', plan TEXT NOT NULL DEFAULT '', workspace TEXT NOT NULL DEFAULT '', deleted REAL NOT NULL, last REAL, summary TEXT NOT NULL DEFAULT '{}');
        """)
        if "scope" not in [r[1] for r in c.execute("PRAGMA table_info(profiles)")]:
            c.execute("ALTER TABLE profiles ADD COLUMN scope TEXT NOT NULL DEFAULT 'personal'")
        if "name_mode" not in [r[1] for r in c.execute("PRAGMA table_info(profiles)")]:
            c.execute("ALTER TABLE profiles ADD COLUMN name_mode TEXT NOT NULL DEFAULT 'auto'")
        cols = [r[1] for r in c.execute("PRAGMA table_info(profiles)")]
        for field in ("identity_email", "identity_plan", "identity_workspace"):
            if field not in cols:
                c.execute(f"ALTER TABLE profiles ADD COLUMN {field} TEXT NOT NULL DEFAULT ''")
        # Preserve names even when a previously connected profile is disconnected.
        for pid, payload in c.execute("SELECT p.id, (SELECT data FROM samples WHERE profile_id=p.id ORDER BY stamp DESC LIMIT 1) FROM profiles p WHERE identity_email=''").fetchall():
            try:
                data=json.loads(payload or "{}")
                c.execute("UPDATE profiles SET identity_email=?, identity_plan=? WHERE id=?", (str(data.get("email") or "")[:200], str(data.get("plan") or "")[:80],pid))
            except (ValueError, TypeError):
                pass

def rows(sql, args=()):
    with sqlite3.connect(DB, timeout=10) as c:
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute(sql, args)]

def write(sql, args=()):
    with sqlite3.connect(DB, timeout=10) as c:
        c.execute(sql, args)

def setting(key, default=""):
    value=rows("SELECT value FROM settings WHERE key=?",(key,))
    return value[0]["value"] if value else default

def set_setting(key,value):
    write("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(key,str(value)))

def activity(kind, detail):
    write("INSERT INTO activity(stamp,kind,detail) VALUES(?,?,?)",(time.time(),str(kind)[:40],str(detail)[:300]))
    write("DELETE FROM activity WHERE id NOT IN (SELECT id FROM activity ORDER BY id DESC LIMIT 100)")

def profiles():
    return rows("SELECT * FROM profiles ORDER BY created")

def get_profile(pid):
    valid = rows("SELECT * FROM profiles WHERE id=?", (pid,))
    if not valid:
        raise ValueError("Perfil não encontrado.")
    return valid[0]

def home(pid):
    # Never use or modify the user's normal ~/.codex directory.
    p = DATA / "perfis" / str(uuid.UUID(pid))
    p.mkdir(parents=True, exist_ok=True)
    cfg = p / "config.toml"
    if not cfg.exists():
        cfg.write_text('cli_auth_credentials_store = "file"\ncheck_for_update_on_startup = false\n', encoding="utf-8")
    else:
        # Migrate older profile configs that explicitly selected the shared OS keyring.
        current = cfg.read_text(encoding="utf-8", errors="replace")
        import re
        updated, count = re.subn(
            r'(?m)^\s*cli_auth_credentials_store\s*=\s*["\'](?:keyring|auto)["\']\s*$',
            'cli_auth_credentials_store = "file"', current, count=1)
        if count:
            cfg.write_text(updated, encoding="utf-8")
    return p

class LoginCancelled(RuntimeError):
    pass

class RPC:
    def __init__(self, pid=None, home_path=None):
        self.pid = pid
        self.home_path = Path(home_path) if home_path else None
        self.q = queue.Queue()
        self.seq = 0
        self.notifications = []
        self.proc = None
        self.auth_session = None
    def __enter__(self):
        global CLI
        # The Microsoft Store can replace codex.exe in a versioned directory
        # while Codex Control is still running. Resolve it for every App Server
        # launch instead of keeping a path that may disappear after an update.
        command = codex_command()
        CLI = command
        if not command:
            raise RuntimeError("Codex CLI não encontrado no PATH. Consulte o guia de instalação.")
        p = self.home_path or home(self.pid)
        self.auth_session = features.ProfileAuthSession(p) if self.pid else nullcontext()
        self.auth_session.__enter__()
        env = dict(os.environ)
        for k in list(env):
            if k.upper() in {"JARVIS_OPENAI_KEY", "GROQ_API_KEY", "CODEX_HOME", "OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL",
                             "CHATGPT_BASE_URL", "OPENAI_ACCESS_TOKEN", "ACCESS_TOKEN", "CODEX_AUTH_JSON"}:
                env.pop(k, None)
        env["CODEX_HOME"] = str(p)
        # Keep each monitored account isolated in its own CODEX_HOME/auth.json.
        self.proc = subprocess.Popen(command + ["app-server", "--listen", "stdio://", "-c", 'cli_auth_credentials_store="file"'],
            cwd=p, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        with LOCK:
            PROCESSES.add(self.proc)
        threading.Thread(target=self.reader, daemon=True).start()
        try:
            self.call("initialize", {
                "clientInfo":{"name":"codex_control_local","title":"Codex Control","version":"0.3.1"},
                "capabilities":{"experimentalApi":True},
            })
            self.send({"method":"initialized"})
            return self
        except Exception:
            self.__exit__(None, None, None)
            raise
    def reader(self):
        try:
            for line in self.proc.stdout:
                try:
                    obj = json.loads(line)
                    if isinstance(obj, dict):
                        self.q.put(obj)
                except ValueError:
                    continue
        finally:
            self.q.put(None)
    def send(self, data):
        self.proc.stdin.write(json.dumps(data, ensure_ascii=False)+"\n")
        self.proc.stdin.flush()
    def receive(self, deadline):
        try:
            msg = self.q.get(timeout=max(0.01, deadline-time.monotonic()))
        except queue.Empty:
            raise TimeoutError("A consulta demorou demais. Verifique a conexão e tente novamente.")
        if msg is None:
            raise RuntimeError("Codex app-server encerrou. Verifique versão e suporte ao armazenamento de credenciais.")
        # Never execute server-requested tools or supply external tokens.
        if "id" in msg and "method" in msg:
            self.send({"id":msg["id"],"error":{"code":-32601,"message":"Read-only monitor; unsupported request"}})
            return {}
        return msg
    def call(self, method, params=None):
        if method not in ALLOWED:
            raise RuntimeError("Operação não permitida pelo monitor.")
        self.seq += 1
        rid = self.seq
        req = {"id":rid,"method":method}
        if params is not None:
            req["params"] = params
        self.send(req)
        deadline = time.monotonic()+MAX_WAIT
        while time.monotonic() < deadline:
            msg = self.receive(deadline)
            if msg.get("id") == rid:
                if "error" in msg:
                    err = msg.get("error", {})
                    # No raw request, token or URL goes into UI or database.
                    code = err.get("code", "?") if isinstance(err, dict) else "?"
                    raise RuntimeError(f"Consulta recusada pelo Codex (código {code}). Verifique login, versão e conexão.")
                return msg.get("result") or {}
            if msg.get("method"):
                self.notifications.append(msg)
        raise TimeoutError("Tempo limite da operação.")
    def login(self):
        r = self.call("account/login/start", {"type":"chatgpt"})
        auth = r.get("authUrl", "")
        u = urlparse(auth)
        if u.scheme != "https" or u.hostname not in {"chatgpt.com","auth.openai.com","auth0.openai.com","login.openai.com"}:
            raise RuntimeError("Endereço oficial de login não reconhecido.")
        login_id = r.get("loginId")
        if not login_id:
            raise RuntimeError("Login não iniciado.")
        with LOCK:
            PENDING[self.pid] = {"url":auth,"expires":time.time()+600}
        # The URL was allow-listed above; open it immediately so reconnect is
        # never dependent on a card rerender or browser popup permission.
        webbrowser.open(auth)
        end = time.monotonic()+600
        while time.monotonic() < end and not STOP.is_set():
            with LOCK:
                cancel = PENDING.get(self.pid, {}).get("cancel")
            if cancel:
                try: self.call("account/login/cancel", {"loginId":login_id})
                except Exception: pass
                raise LoginCancelled("Login cancelado.")
            batch, self.notifications = self.notifications, []
            try:
                batch.append(self.receive(min(end, time.monotonic()+1)))
            except TimeoutError:
                pass
            for msg in batch:
                if msg.get("method") == "account/login/completed":
                    params = msg.get("params", {})
                    if params.get("loginId") == login_id:
                        if params.get("success") is True:
                            return
                        raise RuntimeError("Login não concluído. Tente novamente na conta desejada.")
        try: self.call("account/login/cancel", {"loginId":login_id})
        except Exception: pass
        raise RuntimeError("Tempo de login expirado.")
    def __exit__(self, *_):
        if self.proc:
            try:
                self.proc.stdin.close()
                self.proc.wait(timeout=2)
            except Exception:
                try: self.proc.terminate(); self.proc.wait(timeout=3)
                except Exception:
                    try: self.proc.kill()
                    except Exception: pass
            try:
                self.proc.stdout.close()
            except Exception: pass
            with LOCK: PROCESSES.discard(self.proc)
        if self.auth_session:
            self.auth_session.__exit__(None,None,None)
            self.auth_session=None

def normalize(result):
    """Only record officially returned windows; do not invent missing quotas."""
    by_id=result.get("rateLimitsByLimitId")
    buckets={str(k).lower():v for k,v in by_id.items() if isinstance(v,dict)} if isinstance(by_id,dict) else {}
    one=result.get("rateLimits")
    if isinstance(one,dict):
        code=str(one.get("limitId") or "codex").lower()
        if code not in buckets or not any(buckets[code].get(k) for k in ("primary","secondary")):
            buckets[code]=one
    if 'codex' in buckets:
        buckets={'codex':buckets.pop('codex'),**buckets}
    output = []
    for key, item in buckets.items():
        if not isinstance(item, dict): continue
        windows = []
        for slot in ("primary", "secondary"):
            win = item.get(slot)
            if not isinstance(win, dict): continue
            pct = win.get("usedPercent")
            if isinstance(pct,bool) or not isinstance(pct,(int,float)) or not 0<=pct<=100: pct=None
            duration = win.get("windowDurationMins")
            if isinstance(duration,bool) or not isinstance(duration,(int,float)) or duration<=0: duration=None
            reset = win.get("resetsAt")
            if isinstance(reset,bool) or not isinstance(reset,(int,float)) or reset<=0: reset=None
            windows.append({"slot":slot,"used":pct,"minutes":duration,"reset":reset})
        output.append({"id":str(key)[:120],"name":str(item.get("limitName") or item.get("limitId") or key)[:120],
                       "windows":windows, "reached":item.get("rateLimitReachedType") if isinstance(item.get("rateLimitReachedType"),str) else None})
    return output

def primary_data(payload):
    data=dict(payload)
    buckets=data.get('buckets') or []
    primary=[b for b in buckets if str(b.get('id','')).lower()=='codex']
    if not primary and len(buckets)==1 and not data.get("has_map"):primary=buckets
    data['other_limits']=[b for b in buckets if b not in primary]
    data['buckets']=primary
    return data

def scope_from_plan(plan):
    value=str(plan or "").strip().casefold()
    if any(token in value for token in ("team", "business", "enterprise", "workspace", "edu")):
        return "workspace"
    if any(token in value for token in ("plus", "pro", "personal", "free")):
        return "personal"
    return "pending"

def account_usage(pid, rpc):
    now=time.time()
    cached=USAGE_CACHE.get(pid)
    if cached and now-cached[0] < 60:
        return cached[1]
    try:
        usage=sanitize_usage(rpc.call("account/usage/read"))
        if usage is not None:USAGE_CACHE[pid]=(now,usage)
        return usage
    except Exception:
        return cached[1] if cached else None

def account_contexts(rpc):
    try:
        result=rpc.call("accountSession/list",{"refreshWorkspaceMetadata":True})
        sessions=result.get("sessions") or result.get("accountSessions") or []
        active_id=result.get("activeSessionId")
        session=next((s for s in sessions if s.get("sessionId")==active_id or s.get("isActive")),None)
        if not isinstance(session,dict):return []
        selected=session.get("selectedWorkspaceAccountId")
        contexts=[]
        for workspace in session.get("workspaces") or []:
            account_id=workspace.get("accountId")
            kind=workspace.get("kind")
            if not isinstance(account_id,str) or kind not in ("personal","workspace"):continue
            contexts.append({"account_id":account_id,"kind":kind,"name":str(workspace.get("name") or "")[:80],"selected":account_id==selected})
        return contexts
    except Exception:
        return []

def switch_context(rpc,account_id):
    result=rpc.call("accountSession/list",{"refreshWorkspaceMetadata":True})
    sessions=result.get("sessions") or result.get("accountSessions") or []
    active_id=result.get("activeSessionId")
    session=next((s for s in sessions if s.get("sessionId")==active_id or s.get("isActive")),None)
    if not isinstance(session,dict):raise RuntimeError("O Codex não informou a sessão ativa.")  # noqa: TRY004
    allowed={w.get("accountId") for w in session.get("workspaces") or []}
    if account_id not in allowed:raise RuntimeError("Este contexto não está disponível para a conta.")
    rpc.call("accountSession/switch",{"sessionId":session.get("sessionId"),"accountId":account_id,"allowBrowserLogin":False})

def local_tokens(pid):
    try:
        key=LOCAL_ACCOUNT_KEYS.get(pid)
        if not key:
            auth=json.loads(features.profile_auth(home(pid)))
            key=account_key((auth.get("tokens") or {}).get("account_id"))
            if key:LOCAL_ACCOUNT_KEYS[pid]=key
        if not key:return None
        root=Path(os.environ.get("CODEX_CONTROL_SESSIONS") or (Path.home()/".codex"/"sessions"))
        return scan_local_usage(root,DATA/"local-usage-cache.json").get(key)
    except Exception:
        return None

def collect(pid, rpc):
    account_result=rpc.call("account/read",{"refreshToken":False})
    a = account_result.get("account")
    if not a:
        return None
    if a.get("type") not in ("chatgpt", "personalAccessToken"):
        raise RuntimeError("A sessão encontrada não é uma conta ChatGPT compatível com leitura de cotas. Reconecte usando Entrar com ChatGPT.")
    actual=str(a.get("email") or "").strip().casefold()
    expected=(get_profile(pid).get("identity_email") or "").strip().casefold()
    if expected and expected!=actual:
        raise RuntimeError("A sessão pertence a outro e-mail. Reconecte o perfil correto.")
    limits = rpc.call("account/rateLimits/read")
    routing=account_result.get("workspaceRouting") if isinstance(account_result.get("workspaceRouting"),dict) else {}
    workspace_values={str(v) for v in (limits.get("accountId"),routing.get("chatgptAccountId")) if isinstance(v,str) and v and len(v)<=320 and not any(ch.isspace() for ch in v)}
    if len(workspace_values)>1:raise RuntimeError("A conta e o workspace retornaram identificadores conflitantes.")
    workspace=next(iter(workspace_values),"")
    # Workspace routing can legitimately change for the same authenticated
    # email (Team/Business migrations). The verified email remains the stable
    # profile identity and the current routing is stored with the new sample.
    data = {"email":str(a.get("email") or "")[:200],"plan":str(a.get("planType") or "Não informado")[:80],
            "workspace":workspace,"buckets":normalize(limits),"has_map":bool(limits.get("rateLimitsByLimitId")),
            "usage":account_usage(pid,rpc),"contexts":account_contexts(rpc)}
    detected_scope=scope_from_plan(data["plan"])
    stamp = time.time()
    primary=primary_data(data)['buckets']
    if not primary:raise RuntimeError('Cota principal ausente na resposta do Codex.')
    wins=primary[0]['windows']
    if not any(w['used'] is not None for w in wins):raise RuntimeError('Nenhum saldo numérico retornado pelo Codex.')
    with sqlite3.connect(DB, timeout=10) as c:
        c.execute("INSERT INTO samples VALUES(?,?,?)",(pid,stamp,json.dumps(data)))
        c.execute("UPDATE profiles SET identity_email=?, identity_plan=?, identity_workspace=?, scope=? WHERE id=?",(data["email"],data["plan"],data["workspace"],detected_scope,pid))
        c.execute("DELETE FROM samples WHERE stamp < ?",(stamp-30*86400,))
    return data

def schedule(pid, action):
    get_profile(pid)
    with LOCK:
        if pid in BUSY:
            current=RUNTIME.get(pid,{})
            if action not in ("switch","auto_switch") or current.get("action")!="refresh":return False
        if action in ("login","reauth") and any(v.get("action") in ("login","reauth") for v in RUNTIME.values() if v.get("busy")):
            raise ValueError("Finalize o login em andamento antes de conectar outra conta.")
        BUSY.add(pid)
        previous=RUNTIME.get(pid,{})
        RUNTIME[pid]={"started":time.time(),"previous":previous.get("status"),"failures":previous.get("failures",0),"busy":True,"action":action,"status":"Verificando sessão" if action in ("login","reauth") else "Atualizando"}
        if action in ("login","reauth"):
            LOGIN_WORK.put((pid,action))
        else:
            WORK.put((0 if action in ("switch","auto_switch") else 10,time.monotonic_ns(),pid,action))
    return True

def worker(work_queue=None):
    work_queue = WORK if work_queue is None else work_queue
    while not STOP.is_set():
        try:
            item=work_queue.get(timeout=1)
            _,_,pid,action=item if work_queue is WORK else (0,0,*item)
        except queue.Empty: continue
        result={"busy":False,"status":"Erro"}
        try:
            if action in ("switch","auto_switch"):
                switched=switch_account(pid,automatic=action=="auto_switch")
                result={"busy":False,"status":"Ativa no Codex Desktop","switched":True,**switched}
                continue
            with RPC(pid) as rpc:
                if action=="logout":
                    rpc.call("account/logout")
                    write("DELETE FROM samples WHERE profile_id=?",(pid,))
                    result={"busy":False,"status":"Desconectada"}
                elif action in ("login","reauth"):
                    # Verify the existing login and quota first; a quota request error
                    # is not proof of expired authentication. Only prompt if the
                    # official account read has no ChatGPT session, or explicitly
                    # requested re-authentication.
                    data = collect(pid,rpc) if action=="login" else None
                    if data is None:
                        try:
                            rpc.login()
                        except LoginCancelled:
                            pass
                        data=collect(pid,rpc)
                    result={"busy":False,"status":("Atualizada" if data else "Faça login")}
                elif action=="context":
                    with LOCK:target=CONTEXT_TARGETS.pop(pid,None)
                    if not target:raise RuntimeError("Escolha um contexto válido.")
                    switch_context(rpc,target)
                    data=collect(pid,rpc)
                    result={"busy":False,"status":("Atualizada" if data else "Faça login")}
                else:
                    data=collect(pid,rpc)
                    result={"busy":False,"status":("Atualizada" if data else "Faça login")}
        except Exception as e:
            print(f"REFRESH {pid[:8]} {action}: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            msg = str(e) if isinstance(e,(RuntimeError,TimeoutError)) else "Não foi possível consultar. Verifique a conexão e o Codex CLI."
            with LOCK:
                failures=int(RUNTIME.get(pid,{}).get("failures",0))+1
            preserved=bool(rows("SELECT 1 FROM samples WHERE profile_id=? LIMIT 1",(pid,)))
            if action=="refresh" and preserved and failures<3:
                result={"busy":False,"status":"Última leitura preservada","failures":failures}
            else:
                result={"busy":False,"status":"Erro","error":msg,"failures":failures}
            if action in ("switch", "auto_switch"):
                activity("switch_error", msg)
        finally:
            with LOCK:
                result.setdefault("failures",0)
                result['finished']=time.time()
                result['duration']=round(result['finished']-RUNTIME.get(pid,{}).get('started',result['finished']),2)
                RUNTIME[pid]=result
                BUSY.discard(pid)
                PENDING.pop(pid,None)
            work_queue.task_done()

def poller():
    next_cycle=0.0
    while not STOP.is_set():
        try:
            now=time.monotonic()
            if CLI and now>=next_cycle:
                next_cycle=now+INTERVAL
                with LOCK:
                    login_busy=any(v.get('busy') and v.get('action') in ('login','reauth') for v in RUNTIME.values())
                if login_busy:
                    STOP.wait(1)
                    continue
                for p in profiles():
                    pid=p['id']
                    with LOCK: rt=RUNTIME.get(pid,{})
                    if rt.get('busy') or rt.get('status') in ('Desconectada','Faça login'):continue
                    try:schedule(pid,'refresh')
                    except ValueError:pass
        except sqlite3.Error:
            pass
        STOP.wait(.5)

def identity_name(email):
    """A display label derived from the email, not a verified person's name."""
    local = str(email or "").partition("@")[0].strip()
    if not local:
        return ""
    import re
    parts = re.split(r"[._+\-]+", local)
    return " ".join(p[:1].upper() + p[1:] for p in parts if p)[:60] or local[:60]

def display_name(profile, data):
    if profile.get("name_mode") == "manual":
        return profile.get("name") or "Conta"
    return identity_name((data or {}).get("email") or profile.get("identity_email")) or profile.get("name") or "Nova conta"

def sample_confirmed(last, status, windows, now=None):
    now=time.time() if now is None else now
    fresh=bool(last and now-last<=90 and all(not w.get("reset") or w["reset"]>now for w in windows))
    return fresh and status not in ("Erro", "Faça login", "Desconectada")

def account_sort_key(account, active_id, threshold):
    effective=account.get("effective")
    weekly=account.get("weekly")
    effective=effective if isinstance(effective,(int,float)) else -1
    weekly=weekly if isinstance(weekly,(int,float)) else -1
    confirmed=bool(account.get("confirmed"))
    usable=confirmed and effective>threshold
    return (account.get("id")==active_id,usable,weekly if not usable else effective,
            effective if not usable else weekly,confirmed)

def snapshot():
    result=[]
    for p in profiles():
        pid=p["id"]
        samples=rows("SELECT stamp,data FROM samples WHERE profile_id=? ORDER BY stamp DESC LIMIT 120",(pid,))
        latest=samples[0] if samples else None
        with LOCK:
            rt=dict(RUNTIME.get(pid,{}))
            pending=dict(PENDING.get(pid,{}))
        p.update({"status":rt.get("status","Aguardando consulta"),"busy":rt.get("busy",False),
                  "error":rt.get("error"),"action":rt.get("action"),"pending":pending or None,
                  "last":latest["stamp"] if latest else None,
                  "duration":rt.get("duration"),"attempt":rt.get("finished") or rt.get("started"),
                  "data":primary_data(json.loads(latest["data"])) if latest else None,
                  "history":[{"stamp":s["stamp"],"data":primary_data(json.loads(s["data"]))} for s in reversed(samples)]})
        p["display_name"]=display_name(p,p.get("data"))
        # Prevent historical graphs from mixing different email identities or plans.
        if p.get("data"):
            current=p["data"]
            p["history"]=[h for h in p["history"] if h["data"].get("email")==current.get("email") and h["data"].get("plan")==current.get("plan")]
        ws=[w for b in (p.get('data') or {}).get('buckets',[]) for w in b.get('windows',[])]
        valid={w.get('minutes'):100-w['used'] for w in ws if type(w.get('used')) in (int,float)}
        p['confirmed']=sample_confirmed(p['last'],rt.get('status','Aguardando consulta'),ws)
        p['effective']=min(valid[300],valid[10080]) if 300 in valid and 10080 in valid else (0 if 0 in valid.values() else None)
        p['weekly']=valid.get(10080,-1)
        usage=(p.get('data') or {}).get('usage') or {}
        today=(usage.get('daily') or [])[-1].get('tokens') if usage.get('daily') else None
        lifetime=usage.get('lifetime_tokens')
        historical_windows=[w for h in p.get('history',[]) for b in h.get('data',{}).get('buckets',[]) for w in b.get('windows',[])]
        quota_used=any(type(w.get('used')) in (int,float) and w['used']>0 for w in ws+historical_windows)
        usage_pending=lifetime==0 and quota_used
        local=local_tokens(pid) if usage_pending else None
        p['impact']={"today":estimate_impact(today),
                     "lifetime":estimate_impact(local if local else lifetime),
                     "today_tokens":today,"lifetime_tokens":local if local else (None if usage_pending else lifetime),
                     "usage_pending":usage_pending and not local,"source":'local' if local else 'official',
                     "partial":bool(local)} if usage else None
        result.append(p)
    active_id=setting("active_profile")
    threshold=int(setting("threshold","5"))
    result.sort(key=lambda p:account_sort_key(p,active_id,threshold),reverse=True)
    archived=[]
    for item in rows("SELECT * FROM archived_accounts ORDER BY deleted DESC"):
        try:item.update(json.loads(item.pop("summary") or "{}"))
        except (ValueError,TypeError):pass
        archived.append(item)
    return {"accounts":result,"archived":archived,"cli":bool(CLI),"interval":INTERVAL,"now":time.time(),
            "settings":{"active_profile":active_id,
                        "auto_switch":setting("auto_switch","false")=="true",
                        "auto_resume":setting("auto_resume","true")=="true",
                        "notifications":setting("notifications","true")=="true",
                        "threshold":int(setting("threshold","5"))},
            "activity":rows("SELECT stamp,kind,detail FROM activity ORDER BY id DESC LIMIT 20")}

def auto_target_ready(account, threshold, now=None):
    now=time.time() if now is None else now
    fresh=bool(account.get("last") and now-account["last"]<=90)
    return fresh and isinstance(account.get("effective"),(int,float)) and account["effective"]>threshold

def switch_account(pid, automatic=False):
    profile=get_profile(pid)
    snap=snapshot()
    account=next((a for a in snap["accounts"] if a["id"]==pid),None)
    if not account or not account.get("data"):
        raise RuntimeError("Conta sem leitura válida. Consulte ou reconecte antes da troca.")
    # The automation loop marks the target as "Trocando conta" before this
    # worker runs. That status must not invalidate the quota sample it just
    # validated; use the real sample age and reserve threshold instead.
    threshold=int(setting("threshold","5"))
    if automatic and not auto_target_ready(account,threshold):
        raise RuntimeError("A conta de destino não tem saldo recente acima da reserva configurada.")
    interrupted=find_usage_limited_conversation() if automatic and setting("auto_resume","true")=="true" else None
    previous=setting("active_profile")
    previous_home=home(previous) if previous and rows("SELECT id FROM profiles WHERE id=?",(previous,)) else None
    result=features.switch_profile(home(pid),RECOVERY,previous_home)
    set_setting("active_profile",pid)
    activity("switch",f"Conta ativa: {display_name(profile,account.get('data'))}"+(" (automática)" if automatic else ""))
    if setting("notifications","true")=="true":
        features.notify("Codex Control",f"Conta ativa alterada para {display_name(profile,account.get('data'))}.")
    if interrupted:
        try:
            resume_conversation(interrupted,True)
        except Exception as exc:
            activity("resume_pending",f"Troca concluída; retomada requer ação: {exc}")
    return result

def shared_rpc():
    return RPC(home_path=features.shared_codex_home())

def conversation_list(limit=40):
    if not CLI:return []
    with shared_rpc() as rpc:
        result=rpc.call("thread/list",{"limit":max(1,min(int(limit),100)),"sortKey":"updated_at","sortDirection":"desc","modelProviders":[],"sourceKinds":["cli","vscode","exec","appServer","unknown"],"useStateDbOnly":True})
    output=[]
    for item in result.get("data",[]) if isinstance(result,dict) else []:
        if not isinstance(item,dict) or not isinstance(item.get("id"),str):continue
        status=item.get("status") if isinstance(item.get("status"),dict) else {}
        output.append({"id":item["id"],"title":str(item.get("name") or item.get("preview") or "Conversa")[:120],"source":str(item.get("source") or "unknown")[:30],"cwd":str(item.get("cwd") or "")[:260],"updated":item.get("updatedAt") or item.get("recencyAt"),"status":status.get("type")})
    return output

def find_usage_limited_conversation():
    try:
        with shared_rpc() as rpc:
            listed=rpc.call("thread/list",{"limit":12,"sortKey":"updated_at","sortDirection":"desc","modelProviders":[],"sourceKinds":["cli","vscode","exec","appServer","unknown"],"useStateDbOnly":True})
            for item in listed.get("data",[]) if isinstance(listed,dict) else []:
                tid=item.get("id") if isinstance(item,dict) else None
                if not re_full_thread(tid):continue
                turns=rpc.call("thread/turns/list",{"threadId":tid,"limit":1,"sortDirection":"desc","itemsView":"notLoaded"})
                data=turns.get("data") if isinstance(turns,dict) else None
                if not isinstance(data,list) or not data:continue
                error=data[0].get("error") if isinstance(data[0],dict) else None
                if isinstance(error,dict) and error.get("codexErrorInfo")=="usageLimitExceeded":return tid
    except Exception:
        return None
    return None

def continuation_command(thread_id):
    if not CLI:
        raise RuntimeError("Codex CLI não encontrado.")
    return CLI + ["exec", "resume", thread_id, CONTINUE_PROMPT]

def _watch_continuation(proc, thread_id):
    code=proc.wait()
    with LOCK:
        PROCESSES.discard(proc)
        CONTINUATIONS.pop(thread_id,None)
    if code==0:
        activity("resume_complete",f"Continuação concluída: {thread_id[:16]}")
        if setting("notifications","true")=="true":
            features.notify("Codex Control","O Codex concluiu a continuação automática.")
    else:
        activity("resume_error",f"Continuação encerrou com código {code}: {thread_id[:16]}")

def continue_conversation_background(thread_id):
    with LOCK:
        existing=CONTINUATIONS.get(thread_id)
        if existing and existing.poll() is None:
            raise RuntimeError("A conversa já está sendo continuada.")
    env=dict(os.environ)
    for key in list(env):
        if key.upper() in {"JARVIS_OPENAI_KEY","GROQ_API_KEY","CODEX_HOME","OPENAI_API_KEY","CODEX_API_KEY",
                          "OPENAI_BASE_URL","CHATGPT_BASE_URL","OPENAI_ACCESS_TOKEN","ACCESS_TOKEN","CODEX_AUTH_JSON"}:
            env.pop(key,None)
    shared=features.shared_codex_home()
    env["CODEX_HOME"]=str(shared)
    proc=subprocess.Popen(continuation_command(thread_id),cwd=shared,env=env,stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    with LOCK:
        PROCESSES.add(proc)
        CONTINUATIONS[thread_id]=proc
    threading.Thread(target=_watch_continuation,args=(proc,thread_id),daemon=True).start()
    activity("resume_started",f"Continuação automática iniciada: {thread_id[:16]}")

def resume_conversation(thread_id, send_continue=False):
    if not re_full_thread(thread_id):raise ValueError("Conversa inválida.")
    with shared_rpc() as rpc:
        read=rpc.call("thread/read",{"threadId":thread_id,"includeTurns":False})
        thread=read.get("thread") if isinstance(read,dict) else None
        if not isinstance(thread,dict) or thread.get("id")!=thread_id:raise RuntimeError("O Codex não confirmou a conversa.")
        source=str(thread.get("source") or "unknown")
    if send_continue:
        continue_conversation_background(thread_id)
    features.open_conversation(thread_id)
    activity("resume",f"Conversa retomada: {thread_id[:16]}")
    return {"source":source,"continued":bool(send_continue)}

def re_full_thread(value):
    import re
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}",str(value or "")))

def automation_loop():
    while not STOP.wait(5):
        try:
            if setting("auto_switch","false")!="true":continue
            active=setting("active_profile")
            if not active:continue
            snap=snapshot(); accounts=snap["accounts"]
            current=next((a for a in accounts if a["id"]==active),None)
            threshold=int(setting("threshold","5"))
            if not current or not current.get("confirmed") or current.get("effective") is None or current["effective"]>threshold:continue
            target=next((a for a in accounts if a["id"]!=active and (home(a["id"])/"auth.dpapi").is_file() and a.get("confirmed") and isinstance(a.get("effective"),(int,float)) and a["effective"]>threshold),None)
            if not target:continue
            with LOCK:
                blocking=any(v.get("busy") and v.get("action") in ("login","reauth","switch","auto_switch") for v in RUNTIME.values())
                if blocking:continue
            schedule(target["id"],"auto_switch")
        except Exception:
            pass

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def secure_host(self):
        return self.headers.get("Host") == f"127.0.0.1:{PORT}"
    def authorized(self):
        return self.secure_host() and secrets.compare_digest(self.headers.get("X-Control-Key",""),TOKEN)
    def send_data(self,status,body,ctype="application/json; charset=utf-8"):
        if isinstance(body,dict): body=json.dumps(body,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type",ctype)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; media-src 'self' blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        if not self.secure_host(): return self.send_data(403,{"error":"Acesso local somente."})
        path=urlparse(self.path).path
        if path=="/api/state":
            if not self.authorized(): return self.send_data(403,{"error":"Sessão inválida. Abra pelo INICIAR.bat."})
            return self.send_data(200,snapshot())
        if path=="/api/conversations":
            if not self.authorized(): return self.send_data(403,{"error":"Sessão inválida."})
            try:return self.send_data(200,{"conversations":conversation_list()})
            except Exception as e:return self.send_data(503,{"error":str(e)})
        files={"/":("index.html","text/html"),"/app.js":("app.js","text/javascript"),
               "/premium.js":("premium.js","text/javascript"),"/style.css":("style.css","text/css"),
               "/premium.css":("premium.css","text/css"),"/premium-fixes.css":("premium-fixes.css","text/css"),
               "/impact.css":("impact.css","text/css"),
               "/font.css":("font.css","text/css"),"/spotlight.css":("spotlight.css","text/css"),
               "/premium-motion.css":("premium-motion.css","text/css"),"/premium-motion.js":("premium-motion.js","text/javascript"),
               "/inter-latin.woff2":("inter-latin.woff2","font/woff2"),
               "/app-logo.png":("app-logo.png","image/png")}
        if path in files:
            name,mime=files[path]
            return self.send_data(200,(BASE/name).read_bytes(),mime+"; charset=utf-8")
        self.send_data(404,{"error":"Não encontrado."})
    def do_POST(self):
        if not self.authorized() or self.headers.get("Origin") != f"http://127.0.0.1:{PORT}":
            return self.send_data(403,{"error":"Sessão inválida."})
        try:
            size=int(self.headers.get("Content-Length",0))
            action=urlparse(self.path).path
            if not 0<size<=16384:raise ValueError("Pedido inválido.")
            obj=json.loads(self.rfile.read(size))
            if action=="/api/add":
                name=str(obj.get("name","")).strip()[:60] or "Nova conta"
                with LOCK:
                    if any(v.get("action") in ("login","reauth") for v in RUNTIME.values() if v.get("busy")):
                        raise ValueError("Finalize o login em andamento antes de adicionar outra conta.")
                    if not CLI: raise ValueError("Instale o Codex CLI oficial antes de conectar.")
                    pid=str(uuid.uuid4())
                    scope="pending"
                    write("INSERT INTO profiles(id,name,created,scope,name_mode) VALUES(?,?,?,?,?)",(pid,name,time.time(),scope,"auto"))
                    schedule(pid,"login")
            elif action=="/api/refresh":
                if not CLI:raise ValueError("Codex CLI não localizado. Reinicie após instalar o CLI.")
                for p in profiles():
                    if obj.get('id') and obj['id']!=p['id']:continue
                    with LOCK:
                        status=RUNTIME.get(p["id"],{}).get("status")
                    if status != "Desconectada":
                        schedule(p["id"],"refresh")
            elif action=="/api/settings":
                for key in ("auto_switch","auto_resume","notifications"):
                    if key in obj:set_setting(key,"true" if obj[key] is True else "false")
                if "threshold" in obj:
                    value=int(obj["threshold"])
                    if not 1<=value<=25:raise ValueError("Limite deve ficar entre 1% e 25%.")
                    set_setting("threshold",value)
                activity("settings","Configurações de automação atualizadas")
            else:
                if action=="/api/resume":
                    thread_id=str(obj.get("thread_id","") or obj.get("id", ""))
                    send=obj.get("continue") is True
                    self.send_data(200,{"ok":True,**resume_conversation(thread_id,send)});return
                pid=str(obj.get("id",""))
                get_profile(pid)
                if action=="/api/login": schedule(pid,"login")
                elif action=="/api/reauth": schedule(pid,"reauth")
                elif action=="/api/logout": schedule(pid,"logout")
                elif action=="/api/cancel":
                    with LOCK:
                        if pid in PENDING: PENDING[pid]["cancel"]=True
                elif action=="/api/scope":
                    scope=obj.get("scope")
                    if scope not in ("personal","workspace"): raise ValueError("Tipo inválido.")
                    write("UPDATE profiles SET scope=? WHERE id=?",(scope,pid))
                elif action=="/api/rename":
                    name=str(obj.get("name","")).strip()[:60]
                    if not name: raise ValueError("Digite um nome.")
                    write("UPDATE profiles SET name=?, name_mode='manual' WHERE id=?",(name,pid))
                elif action=="/api/auto_name":
                    write("UPDATE profiles SET name_mode='auto' WHERE id=?",(pid,))
                elif action=="/api/context":
                    account_id=str(obj.get("account_id","")).strip()
                    if not account_id or len(account_id)>320 or any(ch.isspace() for ch in account_id):raise ValueError("Contexto inválido.")
                    with LOCK:CONTEXT_TARGETS[pid]=account_id
                    schedule(pid,"context")
                elif action=="/api/remove":
                    with LOCK:
                        if pid in BUSY and pid in PENDING:
                            PENDING[pid]["cancel"]=True
                    deadline=time.time()+3
                    while pid in BUSY and time.time()<deadline:
                        time.sleep(.1)
                    account=next((a for a in snapshot()["accounts"] if a["id"]==pid),None)
                    with LOCK:
                        if pid in BUSY: raise ValueError("Aguarde a operação atual.")
                        if setting("active_profile")==pid:
                            raise ValueError("Ative outra conta no Codex antes de excluir esta.")
                        profile_dir=DATA / "perfis" / str(uuid.UUID(pid))
                        tomb=DATA / "perfis" / (str(uuid.UUID(pid))+".deleting")
                        if tomb.exists():
                            tomb=DATA / "perfis" / (str(uuid.UUID(pid))+f".{time.time_ns()}.deleting")
                        if profile_dir.exists(): profile_dir.replace(tomb)
                        try:
                            with sqlite3.connect(DB,timeout=10) as c:
                                if account:
                                    summary=json.dumps({"impact":account.get("impact"),"confirmed":account.get("confirmed"),"effective":account.get("effective"),"weekly":account.get("weekly")},ensure_ascii=False)
                                    data=account.get("data") or {}
                                    c.execute("INSERT OR REPLACE INTO archived_accounts(id,name,email,plan,workspace,deleted,last,summary) VALUES(?,?,?,?,?,?,?,?)",(pid,account.get("display_name") or account.get("name") or "Conta",data.get("email") or account.get("identity_email") or "",data.get("plan") or account.get("identity_plan") or "",data.get("workspace") or account.get("identity_workspace") or "",time.time(),account.get("last"),summary))
                                c.execute("DELETE FROM samples WHERE profile_id=?",(pid,))
                                c.execute("DELETE FROM profiles WHERE id=?",(pid,))
                        except Exception:
                            if tomb.exists(): tomb.replace(profile_dir)
                            raise
                        RUNTIME.pop(pid,None)
                        PENDING.pop(pid,None)
                    if tomb.exists(): shutil.rmtree(tomb,ignore_errors=True)
                    activity("remove","Conta e cofre local excluídos")
                elif action=="/api/switch": schedule(pid,"switch")
                else: raise ValueError("Operação desconhecida.")
            self.send_data(200,{"ok":True})
        except ValueError as e: self.send_data(400,{"error":str(e)})
        except Exception: self.send_data(500,{"error":"Não foi possível concluir a operação."})

def cleanup():
    STOP.set()
    SESSION_URL.unlink(missing_ok=True)
    with LOCK:
        for p in list(PROCESSES):
            try: p.terminate()
            except Exception: pass

def main():
    global CLI
    if sys.stdout is None or sys.stderr is None:
        DATA.mkdir(parents=True,exist_ok=True)
        sys.stdout=sys.stderr=open(DATA/"inicio.log","a",encoding="utf8",buffering=1)
    CLI=codex_command()
    init_db()
    if features.recover_switch(RECOVERY):activity("recovery","Troca interrompida restaurada")
    for profile in profiles():
        try:features.seal_profile(home(profile["id"]))
        except Exception as exc:activity("security",f"Proteção pendente em {profile['id'][:8]}: {exc}")
    server=ThreadingHTTPServer(("127.0.0.1",PORT),Handler)
    atexit.register(cleanup)
    # A single refresh worker avoids concurrent App Servers competing for the
    # same official Codex runtime. All profiles are queued in one fixed cycle.
    threading.Thread(target=worker,daemon=True).start()
    threading.Thread(target=worker,args=(LOGIN_WORK,),daemon=True).start()
    threading.Thread(target=poller,daemon=True).start()
    threading.Thread(target=automation_loop,daemon=True).start()
    url=f"http://127.0.0.1:{PORT}/#{TOKEN}"
    SESSION_URL.write_text(url,encoding="utf8")
    if os.name=="nt":
        try:
            from . import launcher as local_launcher
        except ImportError:
            import iniciar as local_launcher
        threading.Thread(target=local_launcher.listen,args=(url,server,STOP),daemon=True).start()
    print("CODEX CONTROL | Painel local iniciado. Mantenha esta janela aberta.",flush=True)
    if not CLI: print("Codex CLI não encontrado; consulte LEIA-ME.txt.",flush=True)
    if "--no-browser" not in sys.argv: webbrowser.open(url)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: cleanup(); server.server_close()

if __name__=="__main__": main()
