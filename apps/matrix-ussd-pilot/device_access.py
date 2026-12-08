"""Device profiles while Google sign-in is disabled. No identity verification is claimed."""
import hashlib,hmac,re,time,uuid
def register(a,identity,data):
    if a.GOOGLE_AUTH_ENABLED:return 410,{'error':'Google sign-in is required.'}
    if not identity:return 401,{'error':'Device credential required.'}
    if set(data)-{'consent','name','phone'}:return 400,{'error':'Unexpected profile fields.'}
    if data.get('consent') is not True:return 400,{'error':'Service-data notice must be accepted.'}
    installation,secret_hash=identity;now=int(time.time())
    name=data.get('name','');phone=data.get('phone','')
    if not isinstance(name,str) or len(name)>100 or not isinstance(phone,str) or phone and (not re.fullmatch(r'[+0-9 ()-]{7,32}',phone) or not 7<=len(re.sub(r'\D','',phone))<=15):return 400,{'error':'Check the optional profile details.'}
    name=name.strip() or 'App user '+installation[:8]
    with a.activity_db() as c:
        c.execute('BEGIN IMMEDIATE')
        existing=c.execute('SELECT user_id,token_hash,revoked FROM app_installations WHERE id=?',(installation,)).fetchone()
        if existing:
            if not hmac.compare_digest(existing[1],secret_hash):return 409,{'error':'Device credential does not match.'}
            row=c.execute('SELECT name,email,phone,revoked FROM app_users WHERE id=?',(existing[0],)).fetchone()
            if existing[2] or not row or row[3]:return 403,{'error':'Activity sync is disabled for this device. Contact the administrator.'}
            return 200,{'user_id':existing[0],'provider':'device','profile':{'name':row[0],'email':row[1],'phone':row[2]}}
        uid=installation
        if c.execute('SELECT 1 FROM app_users WHERE id=?',(uid,)).fetchone():return 409,{'error':'Device identifier is already registered.'}
        c.execute('INSERT INTO app_users(id,installation,token_hash,created,last_seen,name,phone,email) VALUES(?,?,?,?,?,?,?,?)',(uid,'device:'+installation,'',now,now,name,phone,''))
        c.execute('INSERT INTO app_installations VALUES(?,?,?,?,?,0)',(installation,uid,secret_hash,now,now))
        c.execute('INSERT INTO app_profiles VALUES(?,?,?,?,?)',(uid,now,name,phone,''))
        c.execute("INSERT INTO app_admin_audit(action,user_id,created) VALUES('device_profile_created',?,?)",(uid,now))
    return 200,{'user_id':uid,'provider':'device','profile':{'name':name,'phone':phone,'email':''}}
