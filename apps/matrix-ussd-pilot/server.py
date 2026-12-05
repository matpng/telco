import os, time, secrets, hashlib, hmac, json, html, sqlite3, re, threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
from web_ui import page, home, release_cards, content_page, head, login, format_time

DATA=Path(os.getenv("DATA_DIR","data"))
ORIGIN=os.getenv("PUBLIC_ORIGIN","https://ussd.matrixpng.net").rstrip("/")
PASSWORD=os.getenv("ADMIN_PASSWORD","")
TOKEN=os.getenv("DEVICE_TOKEN","")
CERTIFICATE=os.getenv("RELEASE_CERTIFICATE_SHA256","").replace(":", "").lower()
LOCK=threading.Lock()
SESSIONS={}
ATTEMPTS={}
def esc(x): return html.escape(str(x),quote=True)
def db():
    c=sqlite3.connect(DATA/"results.sqlite3",timeout=10)
    c.execute("CREATE TABLE IF NOT EXISTS results(id TEXT PRIMARY KEY,device TEXT,command TEXT,status TEXT,response TEXT,received INTEGER)")
    c.execute("CREATE TABLE IF NOT EXISTS devices(id TEXT PRIMARY KEY,name TEXT NOT NULL,token_hash TEXT UNIQUE NOT NULL,created INTEGER NOT NULL,revoked INTEGER NOT NULL DEFAULT 0)")
    return c
def device(authorization):
    if not authorization.startswith("Bearer "): return None
    token=authorization[7:]
    if not 32<=len(token)<=256: return None
    digest=hashlib.sha256(token.encode()).hexdigest()
    with db() as c:
        row=c.execute("SELECT id,name FROM devices WHERE token_hash=? AND revoked=0",(digest,)).fetchone()
    return row
def _verified_releases():
    result=[]
    for p in (DATA/"releases").glob("*.json"):
        try:
            d=json.loads(p.read_text())
            if not CERTIFICATE or d.get("certificateSha256")!=CERTIFICATE or d.get("package")!="net.matrixpng.ussd": continue
            name=d["file"]
            if not re.fullmatch(r"[A-Za-z0-9_.-]+\.apk",name): continue
            f=p.parent/name
            if not f.is_file() or f.is_symlink(): continue
            with f.open("rb") as stream: digest=hashlib.file_digest(stream,"sha256").hexdigest()
            if digest!=d["sha256"]: continue
            result.append((int(d["versionCode"]),d))
        except (OSError,ValueError,KeyError,TypeError): continue
    unique={}
    for code,d in sorted(result,key=lambda x:x[0],reverse=True):
        if code not in unique: unique[code]=d
    return list(unique.values())[:3]
RELEASE_LOCK=threading.Lock()
RELEASE_CACHE_KEY=None
RELEASE_CACHE=[]
def releases():
    # Hash once per actual file change, not once per visitor. Include inode and
    # change time so replacing a file without changing its length invalidates it.
    global RELEASE_CACHE_KEY,RELEASE_CACHE
    with RELEASE_LOCK:
        fingerprint=[]
        for p in sorted((DATA/"releases").glob("*")):
            if p.suffix not in (".apk",".json"): continue
            try:
                stat=p.lstat()
                fingerprint.append((p.name,stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns))
            except OSError: continue
        key=(str(DATA.resolve()),CERTIFICATE,tuple(fingerprint))
        if key!=RELEASE_CACHE_KEY:
            RELEASE_CACHE=_verified_releases()
            RELEASE_CACHE_KEY=key
        return [dict(item) for item in RELEASE_CACHE]
class H(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(15)
    def log_message(self,fmt,*args):
        # Credentials are accepted only in POST bodies/headers, never in URLs.
        print(json.dumps({"event":"http","method":self.command,"path":urlsplit(self.path).path,"status":str(args[1]) if len(args)>1 else ""}),flush=True)
    def headers_for(self,status,length,kind,extra=None):
        self.send_response(status)
        self.send_header("Content-Type",kind)
        self.send_header("Content-Length",str(length))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","same-origin")
        self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'")
        for k,v in (extra or {}).items(): self.send_header(k,v)
        self.end_headers()
    def send(self,status,body,kind="text/plain; charset=utf-8",extra=None):
        if isinstance(body,str): body=body.encode()
        self.headers_for(status,len(body),kind,extra)
        if self.command!="HEAD": self.wfile.write(body)
    def do_HEAD(self): self.do_GET()
    def view(self,title,body,status=200):
        self.send(status,page(title,body,urlsplit(self.path).path),"text/html; charset=utf-8")
    def session(self):
        m=re.search(r"(?:^|;\s*)__Host-session=([a-f0-9]{64})(?:;|$)",self.headers.get("Cookie",""))
        s=m.group(1) if m else ""
        with LOCK: return s if SESSIONS.get(s,0)>time.time() else ""
    def redirect(self,path,cookie):
        self.send(303,b"",extra={"Location":path,"Set-Cookie":cookie})
    def cards(self):
        return release_cards(releases())
    def do_GET(self):
        path=urlsplit(self.path).path
        if path=="/": return self.view("Mobile enquiries, made simpler",home(releases()))
        if path in ("/download","/download/"):
            return self.view("Android downloads",head("Android downloads","Your next enquiry<br>starts here.","Download the latest signed preview. The previous two releases are here if you need them.")+"<section>"+self.cards()+"</section><section class='notice warning'><strong>Before you install.</strong> Android 8.0+ is required. Use authorised test SIMs; physical carrier testing is pending. Install updates over the existing app to keep local history.</section><div class='actions'><a class='btn secondary' href='/guide#install'>Installation guide →</a><a class='btn secondary' href='/privacy'>Read the privacy notice →</a></div>")
        content=content_page(path)
        if content: return self.view(*content)
        if path.startswith("/download/"):
            name=path.split("/")[-1]
            if any(d["file"]==name for d in releases()):
                f=DATA/"releases"/name
                with f.open("rb") as stream:
                    self.headers_for(200,f.stat().st_size,"application/vnd.android.package-archive",{"Content-Disposition":'attachment; filename="'+name+'"'})
                    if self.command!="HEAD":
                        while chunk:=stream.read(65536): self.wfile.write(chunk)
                return
        if path=="/healthz": return self.send(200,'{"status":"ok"}',"application/json")
        if path=="/api/releases": return self.send(200,json.dumps({"releases":releases()}),"application/json")
        if path=="/api/device":
            current=device(self.headers.get("Authorization",""))
            if not current: return self.send(401,'{"error":"unauthorized"}',"application/json")
            return self.send(200,json.dumps({"id":current[0],"name":current[1],"origin":ORIGIN}),"application/json")
        if path=="/admin":
            if not self.session(): return self.view("Administrator login",login())
            with db() as c:
                rows=c.execute("SELECT device,command,status,response,received FROM results ORDER BY received DESC LIMIT 100").fetchall()
                devices=c.execute("SELECT id,name,revoked FROM devices ORDER BY created DESC").fetchall()
            devices_html=''.join('<div class="device-row"><div><strong>'+esc(name)+'</strong><br><span class="tag">'+('Revoked' if revoked else 'Enrolled')+'</span></div>'+('' if revoked else '<form method="post" action="/admin/revoke"><input type="hidden" name="id" value="'+esc(did)+'"><button class="btn secondary small">Revoke '+esc(name)+'</button></form>')+'</div>' for did,name,revoked in devices)
            labels=("Device","Command","Status","Response","Received")
            rows_html=''.join('<tr>'+''.join('<td data-label="'+label+'"'+(' class="response"' if label=='Response' else '')+'>'+esc(format_time(value) if label=='Received' else value)+'</td>' for label,value in zip(labels,row))+'</tr>' for row in rows)
            return self.view("Administration",'<section class="admin-head"><div><span class="eyebrow">Your gateway</span><h1>Gateway administration</h1><p class="small">Phones you authorise. Results they choose to share.</p></div><form method="post" action="/logout"><button class="btn secondary small">Sign out</button></form></section><section class="grid two"><div class="card"><h2>Connect a phone</h2><p>Create a device token and enter it in the Android app’s Settings. Each phone should have its own token.</p><form method="post" action="/admin/devices"><label for="device-name">Device name</label><input id="device-name" name="name" maxlength="64" placeholder="For example, office test phone" required><button class="btn">Create device token →</button></form></div><div class="card"><h2>Android devices</h2>'+ (devices_html or '<p class="empty">No enrolled phones yet. Start by creating a device token.</p>')+'</div></section><section class="card"><h2>Received enquiries</h2><p class="small">Latest 100 explicitly shared results. Times are shown in Papua New Guinea time.</p>'+('<div class="table-wrap"><table class="results"><thead><tr>'+''.join('<th scope="col">'+label+'</th>' for label in labels)+'</tr></thead><tbody>'+rows_html+'</tbody></table></div>' if rows else '<p class="empty">No shared results yet. Local phone enquiries appear here only after the user chooses Share.</p>')+'</section>')
        return self.view("Page not found",head("404","Let’s get you back.","This page or download is not available.")+'<p><a class="btn" href="/">Back to the homepage →</a></p>',404)
    def do_POST(self):
        path=urlsplit(self.path).path
        try:
            n=int(self.headers.get("Content-Length","0"))
            if not 0<=n<=32768: return self.send(413,"Invalid body size")
            raw=self.rfile.read(n)
            if path in ("/login","/logout") or path.startswith("/admin/"):
                if self.headers.get("Origin")!=ORIGIN: return self.send(403,"Origin rejected")
            if path.startswith("/admin/") and not self.session():
                return self.send(401,"Sign in required")
            if path=="/admin/devices":
                name=parse_qs(raw.decode()).get("name",[""])[0].strip()
                if not 1<=len(name)<=64: return self.send(400,"Invalid device name")
                token=secrets.token_urlsafe(32); did=secrets.token_hex(16)
                with db() as c: c.execute("INSERT INTO devices(id,name,token_hash,created) VALUES(?,?,?,?)",(did,name,hashlib.sha256(token.encode()).hexdigest(),int(time.time())))
                return self.view("Device enrolled",'<section class="card login"><span class="eyebrow">Device created</span><h1>'+esc(name)+'</h1><p>Enter this token in Settings → Connect gateway on the Android phone. It is shown once. Keep it private.</p><p class="token"><code>'+esc(token)+'</code></p><div class="notice">Use this device token on the phone. Keep your administrator password separate.</div><p style="margin-top:20px"><a class="btn" href="/admin">Back to administration →</a></p></section>')
            if path=="/admin/revoke":
                did=parse_qs(raw.decode()).get("id",[""])[0]
                with db() as c: c.execute("UPDATE devices SET revoked=1 WHERE id=?",(did,))
                return self.send(303,b"",extra={"Location":"/admin"})
            if self.headers.get("Transfer-Encoding"):
                return self.send(403,"Origin rejected")
            if path=="/login":
                now=time.time()
                address=self.headers.get("X-Real-IP",self.client_address[0])[:80]
                with LOCK:
                    for key in list(ATTEMPTS):
                        ATTEMPTS[key]=[t for t in ATTEMPTS[key] if now-t<300]
                        if not ATTEMPTS[key]: del ATTEMPTS[key]
                    times=ATTEMPTS.setdefault(address,[])
                    if len(times)>=12: return self.view("Try again later",login("Too many sign-in attempts. Wait five minutes, then try again."),429)
                    times.append(now)
                pw=parse_qs(raw.decode()).get("password",[""])[0]
                if not hmac.compare_digest(pw.encode(),PASSWORD.encode()): return self.view("Sign-in unsuccessful",login("That password was not accepted. Check it and try again."),403)
                s=secrets.token_hex(32)
                with LOCK:
                    for key in list(SESSIONS):
                        if SESSIONS[key]<=now: del SESSIONS[key]
                    SESSIONS[s]=now+3600
                    ATTEMPTS.pop(address,None)
                return self.redirect("/admin","__Host-session="+s+"; Secure; HttpOnly; SameSite=Strict; Path=/; Max-Age=3600")
            if path=="/logout":
                s=self.session()
                with LOCK: SESSIONS.pop(s,None)
                return self.redirect("/","__Host-session=; Secure; HttpOnly; SameSite=Strict; Path=/; Max-Age=0")
            if path=="/api/results":
                current=device(self.headers.get("Authorization",""))
                if not current: return self.send(401,"Unauthorized")
                d=json.loads(raw)
                if not isinstance(d,dict): return self.send(400,"Invalid fields")
                values=[d["id"],current[0]+":"+current[1],d["command"],d["status"],d["response"]]
                if any(not isinstance(v,str) for v in values) or any(len(v)>128 for v in values[:4]) or len(values[4])>8192: return self.send(400,"Invalid fields")
                if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,100}",values[0]) or values[3] not in ("received","failed","timeout","menu_observed"): return self.send(400,"Invalid fields")
                if values[2] not in ("*120#","*124#","*130#","*100#","*999#"): return self.send(400,"Command not allowed for pilot")
                values[0]=current[0]+":"+values[0]
                with db() as c:
                    prior=c.execute("SELECT device,command,status,response FROM results WHERE id=?",(values[0],)).fetchone()
                    if prior and tuple(values[1:])!=prior: return self.send(409,"Result identifier already used")
                    c.execute("INSERT OR IGNORE INTO results VALUES(?,?,?,?,?,?)",(*values,int(time.time())))
                return self.send(200,'{"accepted":true}',"application/json")
            return self.send(404,"Not found")
        except (ValueError,KeyError,TypeError): return self.send(400,"Invalid request")
        except sqlite3.Error: return self.send(503,"Storage unavailable")
if __name__=="__main__":
    os.umask(0o077)
    if len(PASSWORD)<16 or not ORIGIN.startswith("https://"): raise SystemExit("Configure a strong admin password and HTTPS origin")
    DATA.mkdir(parents=True,exist_ok=True)
    (DATA/"releases").mkdir(exist_ok=True)
    ThreadingHTTPServer((os.getenv("BIND_HOST","0.0.0.0"),int(os.getenv("PORT","8080"))),H).serve_forever()
