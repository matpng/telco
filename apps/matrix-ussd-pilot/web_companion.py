"""Google user sessions and the browser companion; administrator access stays separate."""
import hashlib,hmac,json,re,secrets,time,uuid
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

COOKIE='__Host-mx-session'
FIREBASE={'apiKey':'AIzaSyBfQh_VXtkBm8Nd1DxzxEQqASaaYOflXqk','authDomain':'mxussd.firebaseapp.com','projectId':'mxussd','appId':'1:367196106401:web:c5bfd1ae430cf9beb08ae0'}
def digest(value):return hashlib.sha256(value.encode()).hexdigest()
def profile_matches(h,s):
    # Optional for older installed/cached clients; new clients bind every user
    # request to the profile visible when the action began. Never trust it as auth.
    expected=h.headers.get('X-Mx-Profile')
    return expected is None or bool(s and s['user'] and hmac.compare_digest(expected.encode('utf-8'),s['user'].encode('utf-8')))
def schema(c):
    c.executescript('''
    CREATE TABLE IF NOT EXISTS web_sessions(token_hash TEXT PRIMARY KEY,user_id TEXT,installation TEXT NOT NULL,csrf TEXT NOT NULL,created INTEGER NOT NULL,expires INTEGER NOT NULL,recovery INTEGER NOT NULL DEFAULT 0);
    CREATE INDEX IF NOT EXISTS web_session_expiry ON web_sessions(expires);
    CREATE TABLE IF NOT EXISTS web_challenges(id TEXT PRIMARY KEY,session_hash TEXT NOT NULL,nonce_hash TEXT NOT NULL,created INTEGER NOT NULL,expires INTEGER NOT NULL);
    ''')
def session(h,a):
    m=re.search(r'(?:^|;\s*)'+COOKIE+r'=([a-f0-9]{64})(?:;|$)',h.headers.get('Cookie',''))
    if not m:return None
    key=digest(m[1])
    with a.activity_db() as c:
        row=c.execute('SELECT user_id,installation,csrf,created,expires,recovery FROM web_sessions WHERE token_hash=?',(key,)).fetchone()
        if not row or row[4]<time.time():return None
        if row[0] and not c.execute('SELECT 1 FROM app_users WHERE id=? AND revoked=0',(row[0],)).fetchone():return None
    return dict(zip(('user','installation','csrf','created','expires','recovery'),row),key=key)
def admin_session(h,values):
    a=SimpleNamespace(**values);s=session(h,a)
    if not a.GOOGLE_AUTH_ENABLED or not s or not s['user'] or not a.GOOGLE_ADMIN_EMAILS or time.time()-s['created']>=3600:return ''
    with a.activity_db() as c:p=profile(c,s['user'])
    return 'google:'+s['key'] if p and p['email'].lower() in a.GOOGLE_ADMIN_EMAILS else ''
def remove_session(h,values):
    a=SimpleNamespace(**values);s=session(h,a)
    if s:
        with a.activity_db() as c:
            c.execute('DELETE FROM web_challenges WHERE session_hash IN (SELECT token_hash FROM web_sessions WHERE installation=?)',(s['installation'],))
            c.execute('DELETE FROM web_sessions WHERE installation=?',(s['installation'],))

def create_session(c,user=None,installation=None,age=1800):
    token=secrets.token_hex(32);now=int(time.time())
    s={'key':digest(token),'user':user,'installation':installation or str(uuid.uuid4()),'csrf':secrets.token_hex(32),'created':now,'expires':now+age,'recovery':0}
    c.execute('INSERT INTO web_sessions VALUES(?,?,?,?,?,?,0)',(s['key'],user,s['installation'],s['csrf'],now,now+age))
    cookie=f'{COOKIE}={token}; Secure; HttpOnly; SameSite=Lax; Path=/; Max-Age={age}'
    return s,cookie
def reply(h,code,data,cookie=None):
    h.send(code,json.dumps(data),'application/json',{'Set-Cookie':cookie} if cookie else None);return True
def profile(c,uid):
    row=c.execute('SELECT name,email,phone FROM app_users WHERE id=? AND revoked=0',(uid,)).fetchone()
    if not row:return None
    return dict(zip(('name','email','phone'),row),user_id=uid)
def verify_firebase_token(token,a,created):
    # Official verifier checks the RS256 signature, expiry and project audience.
    from google.oauth2 import id_token
    from google.auth.transport.requests import Request
    from google.auth.exceptions import TransportError,GoogleAuthError
    import requests,base64
    if not isinstance(token,str) or len(token)>10000 or not re.fullmatch(r'[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+',token):raise ValueError('Malformed token')
    header=json.loads(base64.urlsafe_b64decode(token.split('.')[0]+'='*((-len(token.split('.')[0]))%4)))
    if header.get('alg')!='RS256' or not isinstance(header.get('kid'),str):raise ValueError('Unexpected token')
    with requests.Session() as s:
        transport=Request(session=s)
        def request(*args,**kwargs):return a.cached_google_request(transport,header['kid'],*args,**kwargs)
        try:claims=id_token.verify_firebase_token(token,request,audience='mxussd')
        except TransportError:raise
        except GoogleAuthError as e:raise ValueError('Identity rejected') from e
    provider=claims.get('firebase',{})
    subjects=provider.get('identities',{}).get('google.com',[])
    now=int(time.time());auth_time=claims.get('auth_time',0)
    if claims.get('iss')!='https://securetoken.google.com/mxussd' or claims.get('email_verified') is not True or provider.get('sign_in_provider')!='google.com' or not isinstance(subjects,list) or len(subjects)!=1 or not isinstance(subjects[0],str) or not 1<=len(subjects[0])<=255:raise ValueError('Google identity required')
    if not isinstance(claims.get('sub'),str) or not 1<=len(claims['sub'])<=128 or not isinstance(auth_time,(int,float)) or auth_time<created-60 or not 0<=now-auth_time<=300:raise ValueError('Fresh sign-in required')
    return {**claims,'sub':subjects[0]}
def get(h,path,values):
    if path not in ('/','/app','/app/','/signin','/signin/','/api/web/session','/api/web/history') and not path.startswith('/app-assets/'):return False
    a=SimpleNamespace(**values)
    if path.startswith('/app-assets/'):
        name=path.removeprefix('/app-assets/')
        if not re.fullmatch(r'[a-zA-Z0-9_.-]+(?:/[a-zA-Z0-9_.-]+)*',name) or any(part in ('.','..') for part in name.split('/')):return reply(h,404,{'error':'Asset unavailable'})
        file=Path(__file__).parent/'assets'/name
        if not file.is_file() or file.is_symlink():return reply(h,404,{'error':'Asset unavailable'})
        kinds={'.js':'text/javascript; charset=utf-8','.css':'text/css; charset=utf-8','.wasm':'application/wasm','.gz':'application/gzip','.json':'application/json'}
        h.send(200,file.read_bytes(),kinds.get(file.suffix,'application/octet-stream'));return True
    if path in ('/','/app','/app/','/signin','/signin/'):
        from web_app_ui import companion
        h.view('MxUSSD · Your networks',companion(path=='/',a.GOOGLE_AUTH_ENABLED));return True
    s=session(h,a)
    if path=='/api/web/history':
        if not profile_matches(h,s):return reply(h,409,{'error':'The browser profile changed. Refresh to continue.','code':'profile_changed'})
        if not s or not s['user']:return reply(h,401,{'error':'Sign in to view your activity.'})
        with a.activity_db() as c:rows=c.execute('SELECT event,received,metadata,installation FROM app_activity WHERE user_id=? ORDER BY received DESC LIMIT 100',(s['user'],)).fetchall()
        return reply(h,200,{'events':[{'event':r[0],'received':r[1],'data':json.loads(r[2]),'installation':r[3]} for r in rows]})
    address=digest(h.headers.get('X-Real-IP',h.client_address[0])+a.PASSWORD)
    if not a.activity_limit('web-session:'+address,120,300):return reply(h,429,{'error':'Too many attempts. Wait a few minutes and try again.'})
    cookie=None;nonce=secrets.token_urlsafe(32);challenge=str(uuid.uuid4());now=int(time.time())
    with a.activity_db() as c:
        c.execute('DELETE FROM web_sessions WHERE expires<?',(now,));c.execute('DELETE FROM web_challenges WHERE expires<?',(now,))
        if not s:s,cookie=create_session(c)
        elif s['recovery']:
            old=s['key'];s,cookie=create_session(c,s['user'],s['installation'],604800);c.execute('DELETE FROM web_sessions WHERE token_hash=?',(old,))
        p=profile(c,s['user']) if s['user'] else None
        if p:p['is_admin']=a.GOOGLE_AUTH_ENABLED and p['email'].lower() in a.GOOGLE_ADMIN_EMAILS and now-s['created']<3600
        c.execute('INSERT INTO web_challenges VALUES(?,?,?,?,?)',(challenge,s['key'],digest(nonce),now,now+300))
        # Bound outstanding tabs/abandoned login attempts for this session.
        c.execute('DELETE FROM web_challenges WHERE id IN (SELECT id FROM web_challenges WHERE session_hash=? ORDER BY created DESC,rowid DESC LIMIT -1 OFFSET 8)',(s['key'],))
    return reply(h,200,{'google_enabled':a.GOOGLE_AUTH_ENABLED,'profile':p,'csrf':s['csrf'],'challenge':challenge,'nonce':nonce,'client_id':a.GOOGLE_CLIENT_ID if a.GOOGLE_AUTH_ENABLED else '', 'firebase':FIREBASE if a.GOOGLE_AUTH_ENABLED else {}},cookie)
def post(h,path,raw,values):
    if not path.startswith('/api/web/'):return False
    a=SimpleNamespace(**values)
    if h.headers.get('Origin')!=a.ORIGIN:return reply(h,403,{'error':'Open MxUSSD directly to continue securely.'})
    s=session(h,a)
    if not profile_matches(h,s):return reply(h,409,{'error':'The browser profile changed. Refresh to continue.','code':'profile_changed'})
    if not s and path=='/api/web/logout':return reply(h,200,{'signed_out':True},f'{COOKIE}=; Secure; HttpOnly; SameSite=Lax; Path=/; Max-Age=0')
    if not s or not hmac.compare_digest(h.headers.get('X-Mx-CSRF',''),s['csrf']):return reply(h,403,{'error':'Your sign-in page expired. Reload and try again.'})
    if not a.activity_limit('web:'+s['key'],90,300):return reply(h,429,{'error':'Too many attempts. Wait a few minutes and try again.'})
    try:
        d=json.loads(raw)
        if not isinstance(d,dict):raise ValueError()
        now=int(time.time())
        if path=='/api/web/auth/device':
            if a.GOOGLE_AUTH_ENABLED:return reply(h,410,{'error':'Use Google sign-in while it is enabled.'})
            if d.get('consent') is not True:return reply(h,400,{'error':'Agree to the service-data notice to continue.'})
            with a.activity_db() as c:
                c.execute('BEGIN IMMEDIATE')
                if not c.execute('DELETE FROM web_challenges WHERE id=? AND session_hash=? AND expires>=?',(d.get('challenge',''),s['key'],now)).rowcount:return reply(h,401,{'error':'This page expired. Reload and try again.'})
                if s['user']:uid=s['user']
                else:
                    uid=s['installation'];name='App user '+uid[:8]
                    c.execute('INSERT INTO app_users(id,installation,token_hash,created,last_seen,name,phone,email) VALUES(?,?,?,?,?,?,?,?)',(uid,'device:'+uid,'',now,now,name,'',''))
                    c.execute('INSERT INTO app_installations VALUES(?,?,?,?,?,0)',(s['installation'],uid,digest(secrets.token_urlsafe(32)),now,now))
                    c.execute('INSERT INTO app_profiles VALUES(?,?,?,?,?)',(uid,now,name,'',''))
                    c.execute("INSERT INTO app_admin_audit(action,user_id,created) VALUES('web_device_profile_created',?,?)",(uid,now))
                c.execute('UPDATE web_sessions SET user_id=?,expires=?,recovery=1 WHERE token_hash=?',(uid,now+60,s['key']))
                signed,cookie=create_session(c,uid,s['installation'],604800)
                p=profile(c,uid);p['is_admin']=False
            return reply(h,200,{'profile':p,'csrf':signed['csrf']},cookie)
        if path=='/api/web/auth/google':
            if not a.GOOGLE_AUTH_ENABLED:return reply(h,410,{'error':'Google sign-in is temporarily disabled. Continue without Google.'})
            if d.get('consent') is not True:return reply(h,400,{'error':'Please agree to the service-data notice before continuing.'})
            token=d.get('id_token','');provider=d.get('provider','google')
            with a.activity_db() as c:challenge=c.execute('SELECT nonce_hash,created,expires FROM web_challenges WHERE id=? AND session_hash=?',(d.get('challenge',''),s['key'])).fetchone()
            if not challenge or challenge[2]<now:return reply(h,401,{'error':'Sign-in expired. Reload and choose your account again.'})
            try:
                if provider=='google':
                    claims=a.verify_google_token(token)
                    if not hmac.compare_digest(challenge[0],digest(claims.get('nonce',''))):raise ValueError('Nonce mismatch')
                elif provider=='firebase':claims=verify_firebase_token(token,a,challenge[1])
                else:raise ValueError('Unknown provider')
            except (ValueError,TypeError,KeyError):return reply(h,401,{'error':'Google could not verify this sign-in. Choose your account again.'})
            except Exception:return reply(h,503,{'error':'Google verification is temporarily unavailable. Please try again.'})
            with a.activity_db() as c:
                c.execute('BEGIN IMMEDIATE')
                if not c.execute('DELETE FROM web_challenges WHERE id=? AND session_hash=? AND expires>=?',(d['challenge'],s['key'],now)).rowcount:return reply(h,401,{'error':'This sign-in already completed. Reload to recover your session.'})
                prior=c.execute('SELECT id,phone,revoked FROM app_users WHERE google_sub=?',(claims['sub'],)).fetchone()
                if prior and prior[2]:return reply(h,403,{'error':'This account is disabled. Contact the administrator.'})
                uid,phone=(prior[0],prior[1]) if prior else (str(uuid.uuid4()),'')
                if s['user'] and s['user']!=uid:return reply(h,409,{'error':'Sign out before choosing a different Google account.'})
                name=str(claims.get('name') or claims.get('email') or 'Google user')[:100];email=str(claims.get('email',''))[:254]
                if not prior:c.execute('INSERT INTO app_users(id,installation,token_hash,created,last_seen,name,phone,email,google_sub) VALUES(?,?,?,?,?,?,?,?,?)',(uid,'google:'+claims['sub'],'',now,now,name,phone,email,claims['sub']))
                else:c.execute('UPDATE app_users SET name=?,email=?,last_seen=? WHERE id=?',(name,email,now,uid))
                c.execute('INSERT INTO app_profiles VALUES(?,?,?,?,?)',(uid,now,name,phone,email))
                c.execute('INSERT INTO app_installations VALUES(?,?,?,?,?,0) ON CONFLICT(id) DO UPDATE SET last_seen=excluded.last_seen',(s['installation'],uid,digest(secrets.token_urlsafe(32)),now,now))
                # Retain the pre-auth cookie briefly solely for lost-response
                # recovery; normal login receives a fresh, server-generated cookie.
                c.execute('UPDATE web_sessions SET user_id=?,expires=?,recovery=1 WHERE token_hash=?',(uid,now+60,s['key']))
                signed,cookie=create_session(c,uid,s['installation'],604800)
                c.execute("INSERT INTO app_admin_audit(action,user_id,created) VALUES('web_google_signed_in',?,?)",(uid,now))
            return reply(h,200,{'profile':{'name':name,'email':email,'phone':phone,'user_id':uid,'is_admin':email.lower() in a.GOOGLE_ADMIN_EMAILS},'csrf':signed['csrf']},cookie)
        if path=='/api/web/logout':
            remove_session(h,values)
            return reply(h,200,{'signed_out':True},f'{COOKIE}=; Secure; HttpOnly; SameSite=Lax; Path=/; Max-Age=0')
        if not s['user']:return reply(h,401,{'error':'Continue with an app profile to use this feature.'})
        if path=='/api/web/profile':
            phone=d.get('phone','')
            if not isinstance(phone,str) or phone and (not re.fullmatch(r'[+0-9 ()-]{7,32}',phone) or not 7<=len(re.sub(r'\D','',phone))<=15):return reply(h,400,{'error':'Check your mobile number.'})
            with a.activity_db() as c:
                c.execute('UPDATE app_users SET phone=?,last_seen=? WHERE id=?',(phone,now,s['user']));p=profile(c,s['user']);c.execute('INSERT INTO app_profiles VALUES(?,?,?,?,?)',(s['user'],now,p['name'],phone,p['email']))
            return reply(h,200,{'profile':p})
        if path=='/api/web/events':
            event=d.get('event');state=d.get('state','');network=d.get('network','');screen=d.get('screen','')
            if set(d)-{'event','state','network','screen','id'} or event not in ('app_open','screen_view','scan_started','scan_result','topup_validation','topup_outcome','local_history_cleared','enquiry_requested') or state not in ('','started','recognized','ambiguous','failed','incomplete','ready','dialer_opened_unconfirmed','handoff_ready','unsupported','cleared') or network not in ('','digicel','vodafone','bmobile','telikom') or screen not in ('','enquiries','topup','history','settings'):raise ValueError()
            eid=str(uuid.UUID(d.get('id','')));meta=json.dumps({'source':'web','app_version':'web-0.9.2','screen':screen,'state':state,'network':network},sort_keys=True)
            with a.activity_db() as c:
                old=c.execute('SELECT metadata,event FROM app_activity WHERE user_id=? AND event_id=?',(s['user'],eid)).fetchone()
                if old:
                    prior=json.loads(old[0]);incoming=json.loads(meta)
                    prior.pop('app_version',None);incoming.pop('app_version',None)
                    if old[1]!=event or prior!=incoming:return reply(h,409,{'error':'Activity identifier already used.'})
                c.execute('INSERT OR IGNORE INTO app_activity(user_id,event_id,session_id,event,occurred,received,metadata,installation) VALUES(?,?,?,?,?,?,?,?)',(s['user'],eid,s['installation'],event,now,now,meta,s['installation']))
                c.execute('UPDATE app_users SET last_seen=? WHERE id=?',(now,s['user']))
            return reply(h,200,{'accepted':True})
        return reply(h,404,{'error':'Unknown action.'})
    except (ValueError,TypeError,KeyError):return reply(h,400,{'error':'Check the request and try again.'})
