import os, time, secrets, hashlib, hmac, json, html, sqlite3, re, threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs

DATA=Path(os.getenv("DATA_DIR","data"))
ORIGIN=os.getenv("PUBLIC_ORIGIN","https://ussd.matrixpng.net").rstrip("/")
PASSWORD=os.getenv("ADMIN_PASSWORD","")
TOKEN=os.getenv("DEVICE_TOKEN","")
LOCK=threading.Lock()
SESSIONS={}
ATTEMPTS=[]
def esc(x): return html.escape(str(x),quote=True)
def db():
    c=sqlite3.connect(DATA/"results.sqlite3",timeout=10)
    c.execute("CREATE TABLE IF NOT EXISTS results(id TEXT PRIMARY KEY,device TEXT,command TEXT,status TEXT,response TEXT,received INTEGER)")
    return c
def releases():
    result=[]
    for p in (DATA/"releases").glob("*.json"):
        try:
            d=json.loads(p.read_text())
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
def page(title,body):
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+esc(title)+' | Matrix USSD</title><style>'
    'body{margin:0;background:#f3f7f6;color:#12332d;font:16px system-ui}main,nav{max-width:1000px;margin:auto;padding:24px}nav{display:flex;flex-wrap:wrap;justify-content:space-between;gap:18px}a{color:#006959}h1{font-size:clamp(2rem,5vw,3.5rem);line-height:1.08}section{background:white;padding:24px;border:1px solid #dce6e2;border-radius:16px;margin:16px 0;overflow:auto}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px}button,input{font:inherit;padding:12px}button{background:#006959;color:white;border:0;border-radius:8px}td,th{text-align:left;padding:12px;overflow-wrap:anywhere}table{width:100%;border-collapse:collapse}small{overflow-wrap:anywhere}</style></head><body><nav><a href="/">Matrix USSD Gateway</a><div><a href="/download">Downloads</a> · <a href="/admin">Admin</a></div></nav><main>'+body+'<footer><a href="/privacy">Privacy</a> · <a href="/terms">Terms</a></footer></main></body></html>').encode()
class H(BaseHTTPRequestHandler):
    def headers_for(self,status,length,kind,extra=None):
        self.send_response(status)
        self.send_header("Content-Type",kind)
        self.send_header("Content-Length",str(length))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'")
        for k,v in (extra or {}).items(): self.send_header(k,v)
        self.end_headers()
    def send(self,status,body,kind="text/plain; charset=utf-8",extra=None):
        if isinstance(body,str): body=body.encode()
        self.headers_for(status,len(body),kind,extra)
        self.wfile.write(body)
    def view(self,title,body,status=200):
        self.send(status,page(title,body),"text/html; charset=utf-8")
    def session(self):
        m=re.search(r"(?:^|;\s*)__Host-session=([a-f0-9]{64})(?:;|$)",self.headers.get("Cookie",""))
        s=m.group(1) if m else ""
        with LOCK: return s if SESSIONS.get(s,0)>time.time() else ""
    def redirect(self,path,cookie):
        self.send(303,b"",extra={"Location":path,"Set-Cookie":cookie})
    def cards(self):
        return "".join('<section><h3>'+esc(d.get("version",""))+'</h3><p>'+esc(d.get("notes",""))+'</p><a href="/download/'+esc(d["file"])+'">Download APK</a><p><small>SHA-256: '+esc(d["sha256"])+'</small></p></section>' for d in releases()) or '<section>No approved APK releases are available yet.</section>'
    def do_GET(self):
        path=urlsplit(self.path).path
        if path=="/":
            return self.view("Home","<h1>Your mobile networks.<br>One gateway.</h1><p>Native Android USSD and mobile account enquiries for Papua New Guinea.</p><div class='grid'><section><h2>Digicel</h2>Credit and data enquiries</section><section><h2>Vodafone</h2>Account information</section><section><h2>Telikom</h2>Network-specific commands</section></div><p>Carrier compatibility requires physical SIM testing. This is a pilot, not a certified production service.</p><h2>Latest three releases</h2>"+self.cards())
        if path in ("/download","/download/"): return self.view("Downloads","<h1>Android downloads</h1>"+self.cards())
        if path.startswith("/download/"):
            name=path.split("/")[-1]
            if any(d["file"]==name for d in releases()):
                f=DATA/"releases"/name
                with f.open("rb") as stream:
                    self.headers_for(200,f.stat().st_size,"application/vnd.android.package-archive",{"Content-Disposition":'attachment; filename="'+name+'"'})
                    while chunk:=stream.read(65536): self.wfile.write(chunk)
                return
        if path=="/healthz": return self.send(200,'{"status":"ok"}',"application/json")
        if path=="/admin":
            if not self.session(): return self.view("Login",'<section><h1>Administrator login</h1><form method="post" action="/login"><label>Password <input name="password" type="password" autocomplete="current-password" required></label> <button>Sign in</button></form></section>')
            with db() as c: rows=c.execute("SELECT device,command,status,response,received FROM results ORDER BY received DESC LIMIT 100").fetchall()
            return self.view("Admin",'<h1>Gateway administration</h1><form method="post" action="/logout"><button>Sign out</button></form><section><h2>Received enquiries</h2><table><tr><th>Device</th><th>Command</th><th>Status</th><th>Response</th><th>Time (UTC epoch)</th></tr>'+''.join("<tr>"+"".join("<td>"+esc(v)+"</td>" for v in row)+"</tr>" for row in rows)+"</table></section>")
        if path=="/privacy": return self.view("Privacy","<h1>Pilot privacy notice</h1><p>Authorised gateway devices may submit mobile enquiry results, device identifiers and timestamps to the administrator. Do not submit PINs, voucher codes, or unrelated messages. Use only test SIMs until retention, consent and deletion policies are approved.</p>")
        if path=="/terms": return self.view("Terms","<h1>Pilot terms</h1><p>Testing only. Use authorised SIMs and follow carrier terms. Do not automate purchases or transfers. Network availability and responses are not guaranteed.</p>")
        return self.send(404,"Not found")
    def do_POST(self):
        path=urlsplit(self.path).path
        try:
            n=int(self.headers.get("Content-Length","0"))
            if not 0<=n<=32768: return self.send(413,"Invalid body size")
            raw=self.rfile.read(n)
            if path in ("/login","/logout") and self.headers.get("Origin")!=ORIGIN:
                return self.send(403,"Origin rejected")
            if path=="/login":
                now=time.time()
                with LOCK:
                    ATTEMPTS[:]=[t for t in ATTEMPTS if now-t<300]
                    if len(ATTEMPTS)>=12: return self.send(429,"Try later")
                    ATTEMPTS.append(now)
                pw=parse_qs(raw.decode()).get("password",[""])[0]
                if not hmac.compare_digest(pw.encode(),PASSWORD.encode()): return self.send(403,"Invalid login")
                s=secrets.token_hex(32)
                with LOCK:
                    for key in list(SESSIONS):
                        if SESSIONS[key]<=now: del SESSIONS[key]
                    SESSIONS[s]=now+3600
                    ATTEMPTS.clear()
                return self.redirect("/admin","__Host-session="+s+"; Secure; HttpOnly; SameSite=Strict; Path=/; Max-Age=3600")
            if path=="/logout":
                s=self.session()
                with LOCK: SESSIONS.pop(s,None)
                return self.redirect("/","__Host-session=; Secure; HttpOnly; SameSite=Strict; Path=/; Max-Age=0")
            if path=="/api/results":
                if not hmac.compare_digest(self.headers.get("Authorization","").encode(),("Bearer "+TOKEN).encode()): return self.send(401,"Unauthorized")
                d=json.loads(raw)
                values=[d[k] for k in ("id","device","command","status","response")]
                if any(not isinstance(v,str) for v in values) or any(len(v)>128 for v in values[:4]) or len(values[4])>8192: return self.send(400,"Invalid fields")
                if values[2] not in ("*120#","*124#","*130#","*100#","*999#"): return self.send(400,"Command not allowed for pilot")
                with db() as c: c.execute("INSERT OR IGNORE INTO results VALUES(?,?,?,?,?,?)",(*values,int(time.time())))
                return self.send(200,'{"accepted":true}',"application/json")
            return self.send(404,"Not found")
        except (ValueError,KeyError,TypeError): return self.send(400,"Invalid request")
if __name__=="__main__":
    if len(PASSWORD)<16 or len(TOKEN)<32 or PASSWORD==TOKEN or not ORIGIN.startswith("https://"): raise SystemExit("Configure distinct strong secrets and HTTPS origin")
    DATA.mkdir(parents=True,exist_ok=True)
    (DATA/"releases").mkdir(exist_ok=True)
    ThreadingHTTPServer(("0.0.0.0",8080),H).serve_forever()
