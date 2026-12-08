import os, time, secrets, hashlib, hmac, json, html, sqlite3, re, threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
from web_ui import page, home, release_cards, release_details, content_page, head, login, format_time

DATA=Path(os.getenv("DATA_DIR","data"))
ORIGIN=os.getenv("PUBLIC_ORIGIN","https://ussd.matrixpng.net").rstrip("/")
PASSWORD=os.getenv("ADMIN_PASSWORD","")
TOKEN=os.getenv("DEVICE_TOKEN","")
CERTIFICATE=os.getenv("RELEASE_CERTIFICATE_SHA256","").replace(":", "").lower()
LOCK=threading.Lock()
SESSIONS={}
ATTEMPTS={}
SCHEMA_LOCK=threading.Lock()
BASE_SCHEMA_KEY=None
ACTIVITY_SCHEMA_KEY=None
class ClosingConnection(sqlite3.Connection):
    def __exit__(self,*args):
        try:return super().__exit__(*args)
        finally:self.close()
def esc(x): return html.escape(str(x),quote=True)
def db():
    global BASE_SCHEMA_KEY,ACTIVITY_SCHEMA_KEY
    path=DATA/'results.sqlite3';c=sqlite3.connect(path,timeout=10,factory=ClosingConnection)
    key=(str(path.resolve()),path.stat().st_ino)
    with SCHEMA_LOCK:
        if BASE_SCHEMA_KEY!=key:
            c.execute('PRAGMA journal_mode=WAL')
            c.execute("CREATE TABLE IF NOT EXISTS results(id TEXT PRIMARY KEY,device TEXT,command TEXT,status TEXT,response TEXT,received INTEGER)")
            c.execute("CREATE TABLE IF NOT EXISTS devices(id TEXT PRIMARY KEY,name TEXT NOT NULL,token_hash TEXT UNIQUE NOT NULL,created INTEGER NOT NULL,revoked INTEGER NOT NULL DEFAULT 0)")
            c.commit();BASE_SCHEMA_KEY=key;ACTIVITY_SCHEMA_KEY=None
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
        return [release_details(item) for item in RELEASE_CACHE]

# MxUSSD activity credentials can append only to their own user; they never grant admin access.
ACTIVITY_EVENTS={"app_open","screen_view","action","permission","scan_started","scan_result","topup_validation","topup_pending","topup_outcome","enquiry_requested","enquiry_outcome","local_history_cleared","settings_changed","gateway_enrolled","app_error","profile_updated"}
ACTIVITY_FIELDS={"screen","action","network","state","source","app_version","android_version","manufacturer","model","locale","timezone","cause","duration_ms","pin_length","candidate_count","image_width","image_height","brightness","sharpness","layout","count","dropped"}
ACTIVITY_RATE={}
GOOGLE_CLIENT_ID=os.getenv("GOOGLE_WEB_CLIENT_ID","")
GOOGLE_AUTH_ENABLED=os.getenv("GOOGLE_AUTH_ENABLED","false").lower() in ("true","1","yes")
GOOGLE_ADMIN_EMAILS={value.strip().lower() for value in os.getenv("GOOGLE_ADMIN_EMAILS","").split(",") if value.strip()}
GOOGLE_CERT_LOCK=threading.Lock()
GOOGLE_CERT_CACHE={}
def cached_google_request(transport,kid,*args,**kwargs):
    url=args[0] if args else kwargs.get('url','')
    kwargs['timeout']=8
    with GOOGLE_CERT_LOCK:
        now=time.monotonic();cached=GOOGLE_CERT_CACHE.get(url)
        if cached and now<cached['expires'] and (kid in cached['keys'] or now-cached['created']<10):return cached['response']
        response=transport(*args,**kwargs)
        if response.status==200:
            keys=json.loads(response.data)
            headers=getattr(response,'headers',{})
            age=re.search(r'max-age=(\d+)',headers.get('cache-control',headers.get('Cache-Control','')))
            ttl=min(int(age[1]),3600) if age else 300
            GOOGLE_CERT_CACHE[url]={'response':response,'keys':keys,'created':now,'expires':now+ttl}
        return response
def verify_google_token(token):
    # Reject malformed/unexpected algorithms before loading libraries or fetching keys.
    import base64
    if not isinstance(token,str) or len(token)>10000 or not re.fullmatch(r'[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+',token):raise ValueError('Malformed Google token')
    try:
        encoded=token.split('.')[0];header=json.loads(base64.urlsafe_b64decode(encoded+'='*((-len(encoded))%4)))
        if header.get('alg')!='RS256' or not isinstance(header.get('kid'),str) or not 1<=len(header['kid'])<=128:raise ValueError('Unexpected Google token header')
    except (ValueError,TypeError,AttributeError) as error:raise ValueError('Malformed Google token') from error
    # The official library validates signature, issuer, audience and expiry.
    from google.oauth2 import id_token
    from google.auth.transport.requests import Request
    from google.auth.exceptions import GoogleAuthError,TransportError
    import requests
    with requests.Session() as session:
        transport=Request(session=session)
        def bounded_request(*args,**kwargs):
            return cached_google_request(transport,header['kid'],*args,**kwargs)
        try:claims=id_token.verify_oauth2_token(token,bounded_request,GOOGLE_CLIENT_ID)
        except TransportError:raise
        except GoogleAuthError as error:raise ValueError('Google identity rejected') from error
    if not claims.get("sub") or len(claims["sub"])>255 or claims.get("email_verified") is not True:raise ValueError("Unverified Google identity")
    return claims
def activity_schema(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS app_users(id TEXT PRIMARY KEY,installation TEXT UNIQUE NOT NULL,token_hash TEXT NOT NULL,created INTEGER NOT NULL,last_seen INTEGER NOT NULL,name TEXT NOT NULL DEFAULT '',phone TEXT NOT NULL DEFAULT '',email TEXT NOT NULL DEFAULT '',revoked INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS app_activity(user_id TEXT NOT NULL,event_id TEXT NOT NULL,session_id TEXT NOT NULL,event TEXT NOT NULL,occurred INTEGER NOT NULL,received INTEGER NOT NULL,metadata TEXT NOT NULL,PRIMARY KEY(user_id,event_id));
    CREATE INDEX IF NOT EXISTS app_activity_user_time ON app_activity(user_id,received DESC);
    CREATE INDEX IF NOT EXISTS app_activity_event_time ON app_activity(event,received DESC);
    CREATE TABLE IF NOT EXISTS app_profiles(user_id TEXT NOT NULL,created INTEGER NOT NULL,name TEXT NOT NULL,phone TEXT NOT NULL,email TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS app_reviews(user_id TEXT PRIMARY KEY,state TEXT NOT NULL,note TEXT NOT NULL,updated INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS app_admin_audit(id INTEGER PRIMARY KEY AUTOINCREMENT,action TEXT NOT NULL,user_id TEXT NOT NULL,created INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS activity_control(id INTEGER PRIMARY KEY CHECK(id=1),maintenance INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS app_installations(id TEXT PRIMARY KEY,user_id TEXT NOT NULL,token_hash TEXT NOT NULL,created INTEGER NOT NULL,last_seen INTEGER NOT NULL,revoked INTEGER NOT NULL DEFAULT 0);
    CREATE INDEX IF NOT EXISTS app_installations_user ON app_installations(user_id);
    CREATE TABLE IF NOT EXISTS app_auth_challenges(installation TEXT PRIMARY KEY,nonce_hash TEXT NOT NULL,expires INTEGER NOT NULL);
    INSERT OR IGNORE INTO activity_control(id,maintenance) VALUES(1,0);
    CREATE TRIGGER IF NOT EXISTS profile_no_update BEFORE UPDATE ON app_profiles BEGIN SELECT RAISE(ABORT,'Profile snapshots are append-only'); END;
    CREATE TRIGGER IF NOT EXISTS profile_no_user_delete BEFORE DELETE ON app_profiles WHEN (SELECT maintenance FROM activity_control WHERE id=1)=0 BEGIN SELECT RAISE(ABORT,'Server retention controls profile removal'); END;
    CREATE TRIGGER IF NOT EXISTS activity_no_update BEFORE UPDATE ON app_activity BEGIN SELECT RAISE(ABORT,'Activity records are append-only'); END;
    CREATE TRIGGER IF NOT EXISTS activity_no_user_delete BEFORE DELETE ON app_activity WHEN (SELECT maintenance FROM activity_control WHERE id=1)=0 BEGIN SELECT RAISE(ABORT,'Server retention policy controls activity removal'); END;
    """)
    if 'google_sub' not in {row[1] for row in c.execute('PRAGMA table_info(app_users)')}:
        c.execute("ALTER TABLE app_users ADD COLUMN google_sub TEXT")
    if 'installation' not in {row[1] for row in c.execute('PRAGMA table_info(app_activity)')}:
        c.execute("ALTER TABLE app_activity ADD COLUMN installation TEXT NOT NULL DEFAULT ''")
    c.execute("CREATE UNIQUE INDEX IF NOT EXISTS app_users_google_sub ON app_users(google_sub) WHERE google_sub IS NOT NULL")
    import web_companion
    web_companion.schema(c)
    c.commit()
def activity_db():
    global ACTIVITY_SCHEMA_KEY
    c=db()
    with SCHEMA_LOCK:
        if ACTIVITY_SCHEMA_KEY!=BASE_SCHEMA_KEY:
            activity_schema(c);ACTIVITY_SCHEMA_KEY=BASE_SCHEMA_KEY
    return c
def activity_identity(h):
    value=h.headers.get("Authorization","")
    match=re.fullmatch(r"Bearer ([a-f0-9-]{36})\.([A-Za-z0-9_-]{32,100})",value)
    if not match:return None
    installation,secret=match.groups()
    import uuid
    try:uuid.UUID(installation)
    except ValueError:return None
    return installation,hashlib.sha256(secret.encode()).hexdigest()
def activity_user(h):
    identity=activity_identity(h)
    if not identity:return None
    with activity_db() as c:row=c.execute("SELECT u.id,i.token_hash FROM app_installations i JOIN app_users u ON u.id=i.user_id WHERE i.id=? AND i.revoked=0 AND u.revoked=0 AND (u.google_sub IS NOT NULL OR ?=0)",(identity[0],int(GOOGLE_AUTH_ENABLED))).fetchone()
    return row[0] if row and hmac.compare_digest(row[1],identity[1]) else None

def google_profile(identity):
    with activity_db() as c:
        row=c.execute("SELECT u.id,u.name,u.email,u.phone,i.token_hash FROM app_installations i JOIN app_users u ON u.id=i.user_id WHERE i.id=? AND i.revoked=0 AND u.revoked=0 AND u.google_sub IS NOT NULL",(identity[0],)).fetchone()
    if row and hmac.compare_digest(row[4],identity[1]):return {'user_id':row[0],'profile':{'name':row[1],'email':row[2],'phone':row[3]},'provider':'google'}
    return None

def google_auth_post(h,path,raw):
    if not path.startswith('/api/auth/'):return False
    def send(code,data):h.send(code,json.dumps(data),'application/json');return True
    if not GOOGLE_AUTH_ENABLED:return send(410,{'error':'Google sign-in is temporarily disabled. Update MxUSSD to continue without Google.'})
    if not GOOGLE_CLIENT_ID:return send(503,{'error':'Google sign-in setup is pending. Please try again after the administrator connects MxUSSD.'})
    identity=activity_identity(h)
    if not identity:return send(401,{'error':'Installation credential required'})
    address=h.headers.get('X-Real-IP',h.client_address[0])
    address_key=hashlib.sha256((address+PASSWORD).encode()).hexdigest()
    if not activity_limit('google-ip:'+address_key,180,300) or not activity_limit('google:'+identity[0],45,300):return send(429,{'error':'Too many sign-in attempts. Wait and try again.'})
    try:
        data=json.loads(raw)
        if not isinstance(data,dict):raise ValueError()
        now=int(time.time())
        if path in ('/api/auth/challenge','/api/auth/status'):
            recovered=google_profile(identity)
            if path.endswith('/status'):
                return send(200,recovered) if recovered else send(401,{'error':'Google sign-in has not completed. Continue with Google to try again.'})
            nonce=secrets.token_urlsafe(32)
            with activity_db() as c:
                c.execute('DELETE FROM app_auth_challenges WHERE expires<?',(now,))
                c.execute('INSERT INTO app_auth_challenges VALUES(?,?,?) ON CONFLICT(installation) DO UPDATE SET nonce_hash=excluded.nonce_hash,expires=excluded.expires',(identity[0],hashlib.sha256(nonce.encode()).hexdigest(),now+300))
            return send(200,{'client_id':GOOGLE_CLIENT_ID,'nonce':nonce,**(recovered or {})})
        if path=='/api/auth/google':
            token=data.get('id_token')
            if not isinstance(token,str) or not 100<=len(token)<=10000:return send(400,{'error':'Google ID token required'})
            with activity_db() as c:challenge=c.execute('SELECT nonce_hash,expires FROM app_auth_challenges WHERE installation=?',(identity[0],)).fetchone()
            if not challenge or challenge[1]<now:return send(401,{'error':'Sign-in expired. Please try Google sign-in again.'})
            try:claims=verify_google_token(token)
            except (ValueError,TypeError,KeyError):return send(401,{'error':'Google could not verify this sign-in. Please try again.'})
            except Exception:return send(503,{'error':'Google verification is temporarily unavailable. Please try again.'})
            nonce=claims.get('nonce','')
            if not isinstance(nonce,str) or not hmac.compare_digest(challenge[0],hashlib.sha256(nonce.encode()).hexdigest()):return send(401,{'error':'Sign-in verification did not match. Please try again.'})
            name=str(claims.get('name') or claims.get('email') or 'Google user')[:100]
            email=str(claims.get('email',''))[:254]
            import uuid
            with activity_db() as c:
                c.execute('BEGIN IMMEDIATE')
                current=c.execute('SELECT nonce_hash,expires FROM app_auth_challenges WHERE installation=?',(identity[0],)).fetchone()
                if current!=challenge:return send(401,{'error':'Sign-in already completed or expired. Please try again.'})
                prior=c.execute('SELECT id,phone,revoked FROM app_users WHERE google_sub=?',(claims['sub'],)).fetchone()
                if prior and prior[2]:return send(403,{'error':'This app account is disabled. Contact the administrator.'})
                uid,phone=(prior[0],prior[1]) if prior else (str(uuid.uuid4()),'')
                old=c.execute('SELECT user_id,token_hash FROM app_installations WHERE id=?',(identity[0],)).fetchone()
                if old and (old[0]!=uid or not hmac.compare_digest(old[1],identity[1])):return send(409,{'error':'Installation already belongs to another account. Sign out before switching accounts.'})
                if not prior:c.execute('INSERT INTO app_users(id,installation,token_hash,created,last_seen,name,phone,email,google_sub) VALUES(?,?,?,?,?,?,?,?,?)',(uid,'google:'+claims['sub'],'',now,now,name,phone,email,claims['sub']))
                else:c.execute('UPDATE app_users SET name=?,email=?,last_seen=? WHERE id=?',(name,email,now,uid))
                c.execute('INSERT INTO app_profiles VALUES(?,?,?,?,?)',(uid,now,name,phone,email))
                c.execute('INSERT INTO app_installations VALUES(?,?,?,?,?,0) ON CONFLICT(id) DO UPDATE SET last_seen=excluded.last_seen,revoked=0',(identity[0],uid,identity[1],now,now))
                c.execute('DELETE FROM app_auth_challenges WHERE installation=?',(identity[0],))
                c.execute("INSERT INTO app_admin_audit(action,user_id,created) VALUES('google_signed_in',?,?)",(uid,now))
            return send(200,{'user_id':uid,'profile':{'name':name,'email':email,'phone':phone},'provider':'google'})
        return send(404,{'error':'Unknown sign-in endpoint'})
    except (ValueError,TypeError,KeyError):return send(400,{'error':'Invalid sign-in request'})
def activity_limit(key,limit=120,seconds=3600):
    now=time.time()
    with LOCK:
        for old in list(ACTIVITY_RATE):
            ACTIVITY_RATE[old]=[t for t in ACTIVITY_RATE[old] if now-t<seconds]
            if not ACTIVITY_RATE[old]:del ACTIVITY_RATE[old]
        bucket=ACTIVITY_RATE.setdefault(key,[])
        if len(bucket)>=limit:return False
        bucket.append(now);return True
def activity_profile(d):
    values=[d.get(k,"").strip() if isinstance(d.get(k,""),str) else None for k in ("name","phone","email")]
    if any(v is None for v in values) or len(values[0])>100 or len(values[1])>32 or len(values[2])>254:raise ValueError("Invalid profile")
    if len(values[0])<2 or not values[1]:raise ValueError("Name and mobile profile required")
    if values[1] and (not re.fullmatch(r"[+0-9 ()-]{5,32}",values[1]) or not 7<=len(re.sub(r"\D","",values[1]))<=15):raise ValueError("Invalid phone")
    if values[2] and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+",values[2]):raise ValueError("Invalid email")
    return values
def activity_metadata(d):
    if not isinstance(d,dict) or set(d)-ACTIVITY_FIELDS:raise ValueError("Unexpected activity fields")
    safe={}
    for key,value in d.items():
        if key=="layout":
            if not isinstance(value,list) or len(value)>32:raise ValueError("Invalid scan layout")
            if any(not isinstance(box,list) or len(box)!=4 or any(type(v) is not int or not 0<=v<=1000 for v in box) for box in value):raise ValueError("Invalid scan layout")
            safe[key]=value
        elif isinstance(value,str):
            if len(value)>100 or re.search(r"(?:\d[ -]*){8,}|\*121\*|@",value):raise ValueError("Sensitive or oversized activity text")
            safe[key]=value
        elif type(value) in (int,float) and 0<=value<=10**9:safe[key]=value
        else:raise ValueError("Invalid activity value")
    result=json.dumps(safe,separators=(",",":"),sort_keys=True)
    if len(result)>3000:raise ValueError("Oversized activity metadata")
    return result
def activity_post(h,path,raw):
    if not path.startswith("/api/activity/"):return False
    def send(code,data):h.send(code,json.dumps(data),"application/json");return True
    try:
        data=json.loads(raw)
        if not isinstance(data,dict):return send(400,{"error":"Invalid activity request"})
        now=int(time.time())
        if path=="/api/activity/register":
            import device_access
            from types import SimpleNamespace
            address=hashlib.sha256((h.headers.get('X-Real-IP',h.client_address[0])+PASSWORD).encode()).hexdigest()
            if not activity_limit('device-register:'+address,120,300):return send(429,{'error':'Too many profile attempts. Wait a few minutes and retry.'})
            code,result=device_access.register(SimpleNamespace(**globals()),activity_identity(h),data)
            return send(code,result)
        uid=activity_user(h)
        if not uid:return send(401,{"error":"Activity credential rejected"})
        installation=activity_identity(h)[0]
        if not activity_limit("activity:"+uid,600):return send(429,{"error":"Activity rate limit"})
        if path=="/api/activity/profile":
            with activity_db() as c:
                old=c.execute("SELECT name,phone,email FROM app_users WHERE id=?",(uid,)).fetchone()
                is_device=c.execute("SELECT google_sub IS NULL FROM app_users WHERE id=?",(uid,)).fetchone()[0]
                phone=data.get('phone','')
                if not isinstance(phone,str) or (phone and (not re.fullmatch(r'[+0-9 ()-]{7,32}',phone) or not 7<=len(re.sub(r'\D','',phone))<=15)):raise ValueError('Invalid phone')
                name=data.get("name",old[0]) if is_device or not GOOGLE_AUTH_ENABLED else old[0]
                if not isinstance(name,str) or not 1<=len(name.strip())<=100:raise ValueError("Invalid profile name")
                profile=[name.strip(),phone.strip(),old[2]]
                c.execute("UPDATE app_users SET name=?,phone=?,email=?,last_seen=? WHERE id=?",(*profile,now,uid))
                if old!=tuple(profile):
                    c.execute("INSERT INTO app_profiles VALUES(?,?,?,?,?)",(uid,now,*profile))
                    c.execute("INSERT INTO app_admin_audit(action,user_id,created) VALUES('profile_updated',?,?)",(uid,now))
            return send(200,{"accepted":True})
        if path!="/api/activity/events":return send(404,{"error":"Unknown activity endpoint"})
        events=data.get("events")
        if not isinstance(events,list) or not 1<=len(events)<=40:return send(400,{"error":"Use a batch of 1 to 40 events"})
        import uuid
        rows=[]
        for event in events:
            if not isinstance(event,dict) or set(event)-{"id","session","event","occurred","data"}:raise ValueError("Invalid event")
            eid=str(uuid.UUID(event["id"]));session=str(uuid.UUID(event["session"]));kind=event["event"]
            if kind not in ACTIVITY_EVENTS or type(event["occurred"]) is not int:raise ValueError("Unsupported activity event")
            # Original time is retained for offline diagnostics; server receipt time is authoritative.
            occurred=max(0,min(event["occurred"],4102444800))
            rows.append((uid,eid,session,kind,occurred,now,activity_metadata(event.get("data",{}))))
        with activity_db() as c:
            for row in rows:
                old=c.execute("SELECT session_id,event,occurred,metadata FROM app_activity WHERE user_id=? AND event_id=?",row[:2]).fetchone()
                if old and old!=(row[2],row[3],row[4],row[6]):return send(409,{"error":"Event identifier already has different content"})
            for row in rows:c.execute("INSERT OR IGNORE INTO app_activity(user_id,event_id,session_id,event,occurred,received,metadata,installation) VALUES(?,?,?,?,?,?,?,?)",(*row,installation))
            c.execute("UPDATE app_users SET last_seen=? WHERE id=?",(now,uid))
            c.execute("UPDATE app_installations SET last_seen=? WHERE id=?",(now,installation))
        return send(200,{"accepted":[row[1] for row in rows]})
    except (ValueError,TypeError,KeyError,AttributeError):return send(400,{"error":"Invalid or sensitive activity fields"})
def activity_admin(h,path):
    if path not in ("/admin/activity","/admin/users","/admin/activity/export"):return False
    if not h.session():h.view("Administrator login",login(),401);return True
    query=parse_qs(urlsplit(h.path).query);uid=query.get("user",[""])[0];kind=query.get("event",[""])[0];version=query.get("version",[""])[0][:40];search=query.get("q",[""])[0][:100]
    try:page_number=max(0,min(100000,int(query.get("page",["0"])[0])))
    except ValueError:page_number=0
    filters=[];params=[]
    if uid:filters.append("a.user_id=?");params.append(uid)
    if kind:filters.append("a.event=?");params.append(kind)
    if version:filters.append("json_extract(a.metadata,'$.app_version')=?");params.append(version)
    where=" WHERE "+" AND ".join(filters) if filters else ""
    with activity_db() as c:
        totals=c.execute("SELECT COUNT(*),COUNT(DISTINCT user_id),COUNT(DISTINCT session_id) FROM app_activity WHERE received>=?",(int(time.time())-86400,)).fetchone()
        seven=int(time.time())-7*86400
        user_where=" WHERE u.id LIKE ? OR u.name LIKE ? OR u.phone LIKE ? OR u.email LIKE ?" if search else ""
        user_params=(["%"+search+"%"]*4 if search else [])+[page_number*100]
        users=c.execute("SELECT u.id,u.name,u.phone,u.email,u.created,u.last_seen,COUNT(CASE WHEN a.received>="+str(seven)+" THEN 1 END),COUNT(DISTINCT CASE WHEN a.received>="+str(seven)+" THEN a.session_id END),COALESCE(r.state,'new') FROM app_users u LEFT JOIN app_activity a ON a.user_id=u.id LEFT JOIN app_reviews r ON r.user_id=u.id"+user_where+" GROUP BY u.id ORDER BY u.last_seen DESC LIMIT 100 OFFSET ?",user_params).fetchall()
        versions=[r[0] for r in c.execute("SELECT DISTINCT json_extract(metadata,'$.app_version') FROM app_activity WHERE json_extract(metadata,'$.app_version') IS NOT NULL ORDER BY 1 DESC LIMIT 50")]
        rows=c.execute("SELECT a.user_id,a.event,a.occurred,a.received,a.metadata,u.name,a.installation FROM app_activity a JOIN app_users u ON u.id=a.user_id"+where+" ORDER BY a.received DESC,a.rowid DESC LIMIT 100 OFFSET ?",(*params,page_number*100)).fetchall()
        errors=c.execute("SELECT a.event,json_extract(a.metadata,'$.state'),json_extract(a.metadata,'$.cause'),json_extract(a.metadata,'$.app_version'),COUNT(*) FROM app_activity a WHERE a.event IN ('app_error','topup_validation','topup_outcome')"+(' AND '+' AND '.join(filters) if filters else '')+" GROUP BY a.event,json_extract(a.metadata,'$.state'),json_extract(a.metadata,'$.cause'),json_extract(a.metadata,'$.app_version') ORDER BY COUNT(*) DESC LIMIT 12",params).fetchall()
        saved_review=c.execute("SELECT state,note FROM app_reviews WHERE user_id=?",(uid,)).fetchone() if uid else None
        selected_profile=c.execute("SELECT u.name,u.email,u.phone,u.created,u.last_seen,u.revoked,(SELECT COUNT(*) FROM app_installations i WHERE i.user_id=u.id AND i.revoked=0) FROM app_users u WHERE u.id=?",(uid,)).fetchone() if uid else None
    if path.endswith("/export"):
        import csv,io
        out=io.StringIO();writer=csv.writer(out);writer.writerow(["user_id","user_name","installation_id","event","occurred_utc","received_utc","metadata"])
        def cell(v):
            value=str(v);return "'"+value if value.startswith(("=","+","-","@")) else value
        for row in rows:writer.writerow([cell(v) for v in (row[0],row[5],row[6],row[1],row[2],row[3],row[4])])
        h.send(200,out.getvalue(),"text/csv; charset=utf-8",{"Content-Disposition":'attachment; filename="mxussd-activity.csv"'});return True
    header=head("App intelligence","MxUSSD users & activity","Google sign-in is temporarily disabled. New activity uses a device profile; optional details are user-provided. Previous Google-linked records remain independent of local history.")
    summary='<section class="grid"><div class="card"><h2>'+str(totals[0])+'</h2><p>Events in the last 24 hours</p></div><div class="card"><h2>'+str(totals[1])+'</h2><p>Active users in 24 hours</p></div><div class="card"><h2>'+str(totals[2])+'</h2><p>Sessions in 24 hours</p></div></section>'
    navigation='<div class="actions"><a class="btn secondary" href="/admin">Gateway administration</a><a class="btn secondary" href="/admin/users">Users</a><a class="btn secondary" href="/admin/activity">All activity</a><a class="btn secondary" href="/admin/activity/export?user='+esc(uid)+'&event='+esc(kind)+'&version='+esc(version)+'&page='+str(page_number)+'">Export this page as CSV</a></div>'
    user_rows=''.join('<tr><td><a href="/admin/activity?user='+esc(row[0])+'">'+esc(row[1] or row[0])+'</a><br><span class="small">'+esc(row[0])+'</span></td><td>'+esc(row[2])+'<br>'+esc(row[3])+'</td><td>'+esc(format_time(row[5]))+'</td><td>'+str(row[6])+' events<br>'+str(row[7])+' sessions in 7 days<br>'+('Heavy' if row[7]>=20 else 'Regular' if row[7]>=5 else 'Light')+' usage</td><td>'+esc(row[8])+'</td></tr>' for row in users)
    user_table='<section class="card"><h2>Users</h2><form method="get" action="/admin/users"><label>Search name, mobile, email or ID<input name="q" value="'+esc(search)+'" maxlength="100"></label><button class="btn secondary">Find user</button></form><p class="small">Usage levels are based on sessions in the last seven days. Profiles are identified by their device or browser while Google sign-in is disabled. Existing Google-linked history is retained.</p><div class="table-wrap"><table><thead><tr><th>User</th><th>Profile</th><th>Last seen (PNG)</th><th>Usage</th><th>Review</th></tr></thead><tbody>'+user_rows+'</tbody></table></div><a href="/admin/users?page='+str(page_number+1)+'&q='+esc(search)+'">Next users →</a></section>'
    event_rows=[]
    for row in rows:
        meta=json.loads(row[4]);layout=meta.pop("layout",None)
        meta['installation_id']=row[6]
        diagnostic=""
        if layout is not None:
            rects=''.join('<rect x="'+str(box[0])+'" y="'+str(box[1])+'" width="'+str(box[2])+'" height="'+str(box[3])+'" fill="#aac4b8" stroke="#126449"/>' for box in layout)
            diagnostic='<details><summary>Protected scan layout</summary><p class="small">Image dimensions and text positions only. Voucher digits and original photo pixels are not stored.</p><svg viewBox="0 0 1000 1000" width="240" height="160" role="img" aria-label="Protected scan layout"><rect width="1000" height="1000" fill="#f1f5f2"/>'+rects+'</svg></details>'
        event_rows.append('<tr><td><a href="/admin/activity?user='+esc(row[0])+'">'+esc(row[5] or row[0])+'</a></td><td>'+esc(row[1])+'</td><td>'+esc(format_time(row[2]))+'<br><span class="small">Received '+esc(format_time(row[3]))+'</span></td><td><code>'+esc(json.dumps(meta,ensure_ascii=False))+'</code>'+diagnostic+'</td></tr>')
    review='<section class="card"><h2>Admin review</h2><form method="post" action="/admin/activity/review"><label>User ID<input name="user" value="'+esc(uid)+'" required maxlength="36"></label><label>State<select name="state">'+''.join('<option'+(' selected' if saved_review and value==saved_review[0] else '')+'>'+value+'</option>' for value in ('new','investigating','reviewed'))+'</select></label><label>Review notes<input name="note" value="'+esc(saved_review[1] if saved_review else "")+'" maxlength="1000"></label><button class="btn">Save review</button></form><p class="small">Original activity is append-only. Local history deletion and activity credentials cannot erase these records.</p></section>' if uid else ""
    profile_card=('<section class="card"><h2>'+esc(selected_profile[0])+'</h2><p>'+esc(selected_profile[1])+' · '+esc(selected_profile[2] or 'Mobile not supplied')+'</p><p class="small">First seen '+esc(format_time(selected_profile[3]))+' · Last seen '+esc(format_time(selected_profile[4]))+' · '+str(selected_profile[6])+' installations</p><form method="post" action="/admin/activity/'+('enable' if selected_profile[5] else 'revoke')+'"><input type="hidden" name="user" value="'+esc(uid)+'"><button class="btn secondary">'+('Reactivate this app account' if selected_profile[5] else 'Disable this app account')+'</button></form></section>') if selected_profile else ''
    issues='<section class="card"><h2>Common outcomes & errors</h2>'+''.join('<p>'+esc(row[0])+' · '+esc(row[1] or 'unspecified')+' · '+esc(row[2] or '')+' · '+esc(row[3] or '')+' · '+str(row[4])+'</p>' for row in errors)+'</section>'
    body=header+summary+navigation+(user_table if not uid else "")+issues+'<section class="card"><h2>Activity timeline</h2><form method="get"><input type="hidden" name="user" value="'+esc(uid)+'"><label>Event<select name="event"><option value="">All events</option>'+''.join('<option'+(' selected' if name==kind else '')+'>'+name+'</option>' for name in sorted(ACTIVITY_EVENTS))+'</select></label><label>App version<select name="version"><option value="">All versions</option>'+''.join('<option'+(' selected' if value==version else '')+'>'+esc(value)+'</option>' for value in versions)+'</select></label><button class="btn secondary">Filter</button></form><div class="table-wrap"><table><thead><tr><th>User</th><th>Activity</th><th>Time (PNG)</th><th>Diagnostics</th></tr></thead><tbody>'+''.join(event_rows)+'</tbody></table></div><a href="/admin/activity?user='+esc(uid)+'&event='+esc(kind)+'&version='+esc(version)+'&page='+str(page_number+1)+'">Next 100 events →</a></section>'+review
    h.view("App activity",profile_card+body);return True
def activity_review(h,raw):
    fields=parse_qs(raw.decode());uid=fields.get("user",[""])[0];state=fields.get("state",[""])[0];note=fields.get("note",[""])[0]
    if state not in ("new","investigating","reviewed") or len(note)>1000:return h.send(400,"Invalid review")
    with activity_db() as c:
        if not c.execute("SELECT 1 FROM app_users WHERE id=?",(uid,)).fetchone():return h.send(404,"Unknown user")
        c.execute("INSERT INTO app_reviews VALUES(?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET state=excluded.state,note=excluded.note,updated=excluded.updated",(uid,state,note,int(time.time())))
        c.execute("INSERT INTO app_admin_audit(action,user_id,created) VALUES('admin_review',?,?)",(uid,int(time.time())))
    h.send(303,b"",extra={"Location":"/admin/activity?user="+uid})
def activity_backup():
    """Daily private SQLite snapshot, followed by the published 180-day activity retention."""
    import datetime
    DATA.mkdir(parents=True,exist_ok=True)
    directory=DATA/"activity-backups";directory.mkdir(exist_ok=True);directory.chmod(0o700)
    stamp=datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d")
    target=directory/("mxussd-activity-"+stamp+".sqlite3")
    with activity_db() as source:
        destination=sqlite3.connect(target)
        try:source.backup(destination);destination.commit()
        finally:destination.close()
    target.chmod(0o600)
    with target.open("rb") as stream:digest=hashlib.file_digest(stream,"sha256").hexdigest()
    (directory/("mxussd-activity-"+stamp+".json")).write_text(json.dumps({"file":target.name,"sha256":digest,"created":int(time.time())}))
    cutoff=int(time.time())-180*86400
    with activity_db() as c:
        c.execute("UPDATE activity_control SET maintenance=1 WHERE id=1")
        c.execute("DELETE FROM app_activity WHERE received<?",(cutoff,))
        c.execute("DELETE FROM app_profiles WHERE created<?",(int(time.time())-365*86400,))
        c.execute("UPDATE app_users SET name='',phone='',email='' WHERE last_seen<?",(int(time.time())-365*86400,))
        c.execute("UPDATE activity_control SET maintenance=0 WHERE id=1")
    for path in directory.glob("mxussd-activity-*"):
        if re.fullmatch(r"mxussd-activity-[0-9]{8}\.(?:sqlite3|json)",path.name) and time.time()-path.stat().st_mtime>30*86400:path.unlink()
    print("PASS: private activity backup and 180-day retention; local deletion cannot erase admin data",flush=True)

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
        self.send_header("Referrer-Policy","strict-origin-when-cross-origin")
        interactive=urlsplit(self.path).path in ('/','/app','/app/','/signin','/signin/') or urlsplit(self.path).path.startswith('/app-assets/')
        policy="default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
        if interactive:
            policy="default-src 'none'; script-src 'self' https://accounts.google.com/gsi/client https://www.gstatic.com/firebasejs/ 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline' https://accounts.google.com/gsi/style; connect-src 'self' https://accounts.google.com/gsi/ https://identitytoolkit.googleapis.com https://securetoken.googleapis.com https://mxussd.firebaseapp.com; frame-src https://accounts.google.com/gsi/ https://mxussd.firebaseapp.com; img-src 'self' blob: data: https://*.gstatic.com; worker-src 'self' blob:; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
            self.send_header("Cross-Origin-Opener-Policy","same-origin-allow-popups")
        if interactive and not GOOGLE_AUTH_ENABLED:
            policy="default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' blob: data:; worker-src 'self' blob:; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
        self.send_header("Content-Security-Policy",policy)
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
        with LOCK:
            if SESSIONS.get(s,0)>time.time():return s
        import web_companion
        return web_companion.admin_session(self,globals())
    def redirect(self,path,cookie):
        self.send(303,b"",extra={"Location":path,"Set-Cookie":cookie})
    def cards(self):
        return release_cards(releases())
    def do_GET(self):
        path=urlsplit(self.path).path
        import web_companion,sys
        if web_companion.get(self,path,globals()):return
        if activity_admin(self,path):return
        if path=="/": return self.view("Mobile enquiries, made simpler",home(releases()))
        if path in ("/download","/download/"):
            return self.view("Android downloads",head("Android downloads","Your next enquiry<br>starts here.","Download the latest signed Android app. The previous two releases are here if you need them.")+"<section>"+self.cards()+"</section><section class='notice warning'><strong>Before you install.</strong> Android 8.0+ is required. Install updates over the existing app to keep local history.</section><div class='actions'><a class='btn secondary' href='/guide#install'>Installation guide →</a><a class='btn secondary' href='/privacy'>Read the privacy notice →</a></div>")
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
            if not self.session(): return self.view("Administrator login",login(google_enabled=GOOGLE_AUTH_ENABLED))
            with db() as c:
                rows=c.execute("SELECT device,command,status,response,received FROM results ORDER BY received DESC LIMIT 100").fetchall()
                devices=c.execute("SELECT id,name,revoked FROM devices ORDER BY created DESC").fetchall()
            devices_html=''.join('<div class="device-row"><div><strong>'+esc(name)+'</strong><br><span class="tag">'+('Revoked' if revoked else 'Enrolled')+'</span></div>'+('' if revoked else '<form method="post" action="/admin/revoke"><input type="hidden" name="id" value="'+esc(did)+'"><button class="btn secondary small">Revoke '+esc(name)+'</button></form>')+'</div>' for did,name,revoked in devices)
            labels=("Device","Command","Status","Response","Received")
            rows_html=''.join('<tr>'+''.join('<td data-label="'+label+'"'+(' class="response"' if label=='Response' else '')+'>'+esc(format_time(value) if label=='Received' else value)+'</td>' for label,value in zip(labels,row))+'</tr>' for row in rows)
            return self.view("Administration",'<div class="actions"><a class="btn" href="/admin/activity">MxUSSD user activity →</a></div><section class="admin-head"><div><span class="eyebrow">Your gateway</span><h1>Gateway administration</h1><p class="small">Phones you authorise. Results they choose to share.</p></div><form method="post" action="/logout"><button class="btn secondary small">Sign out</button></form></section><section class="grid two"><div class="card"><h2>Connect a phone</h2><p>Create a device token and enter it in the Android app’s Settings. Each phone should have its own token.</p><form method="post" action="/admin/devices"><label for="device-name">Device name</label><input id="device-name" name="name" maxlength="64" placeholder="For example, office test phone" required><button class="btn">Create device token →</button></form></div><div class="card"><h2>Android devices</h2>'+ (devices_html or '<p class="empty">No enrolled phones yet. Start by creating a device token.</p>')+'</div></section><section class="card"><h2>Received enquiries</h2><p class="small">Latest 100 explicitly shared results. Times are shown in Papua New Guinea time.</p>'+('<div class="table-wrap"><table class="results"><thead><tr>'+''.join('<th scope="col">'+label+'</th>' for label in labels)+'</tr></thead><tbody>'+rows_html+'</tbody></table></div>' if rows else '<p class="empty">No shared results yet. Local phone enquiries appear here only after the user chooses Share.</p>')+'</section>')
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
            if path=="/admin/activity/review":return activity_review(self,raw)
            if path in ("/admin/activity/revoke","/admin/activity/enable"):
                uid=parse_qs(raw.decode()).get("user",[""])[0]
                with activity_db() as c:
                    state=0 if path.endswith('/enable') else 1
                    c.execute("UPDATE app_users SET revoked=? WHERE id=?",(state,uid))
                    c.execute("INSERT INTO app_admin_audit(action,user_id,created) VALUES(?,?,?)",('app_account_enabled' if state==0 else 'activity_credential_revoked',uid,int(time.time())))
                return self.send(303,b"",extra={"Location":"/admin/users"})
            import web_companion,sys
            if web_companion.post(self,path,raw,globals()):return
            if google_auth_post(self,path,raw):return
            if activity_post(self,path,raw):return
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
                    if len(times)>=12: return self.view("Try again later",login("Too many sign-in attempts. Wait five minutes, then try again.",GOOGLE_AUTH_ENABLED),429)
                    times.append(now)
                pw=parse_qs(raw.decode()).get("password",[""])[0]
                if not hmac.compare_digest(pw.encode(),PASSWORD.encode()): return self.view("Sign-in unsuccessful",login("That password was not accepted. Check it and try again.",GOOGLE_AUTH_ENABLED),403)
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
                import web_companion
                web_companion.remove_session(self,globals())
                return self.redirect("/","__Host-session=; Secure; HttpOnly; SameSite=Strict; Path=/; Max-Age=0")
            if path=="/api/results":
                current=device(self.headers.get("Authorization",""))
                if not current: return self.send(401,"Unauthorized")
                d=json.loads(raw)
                if not isinstance(d,dict): return self.send(400,"Invalid fields")
                values=[d["id"],current[0]+":"+current[1],d["command"],d["status"],d["response"]]
                if any(not isinstance(v,str) for v in values) or any(len(v)>128 for v in values[:4]) or len(values[4])>8192: return self.send(400,"Invalid fields")
                if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,100}",values[0]) or values[3] not in ("received","failed","timeout","menu_observed"): return self.send(400,"Invalid fields")
                if values[2] not in ("*120#","*124#","*130#","*100#","*999#"): return self.send(400,"Unsupported enquiry command")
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
    import sys
    if "--activity-backup" in sys.argv:activity_backup();raise SystemExit(0)
    if len(PASSWORD)<16 or not ORIGIN.startswith("https://"): raise SystemExit("Configure a strong admin password and HTTPS origin")
    DATA.mkdir(parents=True,exist_ok=True)
    (DATA/"releases").mkdir(exist_ok=True)
    with activity_db():pass
    if GOOGLE_CLIENT_ID and GOOGLE_AUTH_ENABLED:
        # Load verification code before accepting interactive sign-in requests.
        from google.oauth2 import id_token
        from google.auth.transport.requests import Request
        import requests
        def warm_google_keys():
            while True:
                try:
                    with requests.Session() as session:
                        cached_google_request(Request(session=session),'__warm__','https://www.googleapis.com/oauth2/v1/certs')
                except Exception:pass
                time.sleep(1800)
        threading.Thread(target=warm_google_keys,daemon=True,name='google-public-key-cache').start()
    ThreadingHTTPServer.daemon_threads=True
    ThreadingHTTPServer((os.getenv("BIND_HOST","0.0.0.0"),int(os.getenv("PORT","8080"))),H).serve_forever()

