import json,uuid,sqlite3
from unittest.mock import patch
from test_gateway import GatewayHTTPTest,gateway
class ActivityHTTPTest(GatewayHTTPTest):
    def setUp(self):
        super().setUp()
        self.mode=patch.object(gateway,"GOOGLE_AUTH_ENABLED",True);self.mode.start()
        self.claims={};self.client=patch.object(gateway,'GOOGLE_CLIENT_ID','123.apps.googleusercontent.com');self.client.start()
        def verify(token):
            if token not in self.claims:raise ValueError('Invalid token')
            return self.claims[token]
        self.verifier=patch.object(gateway,'verify_google_token',side_effect=verify);self.verifier.start()
        gateway.ACTIVITY_RATE.clear()
    def tearDown(self):
        self.verifier.stop();self.client.stop();self.mode.stop();super().tearDown()
    def identity(self):
        return {'Authorization':'Bearer '+str(uuid.uuid4())+'.'+'a'*43,'Content-Type':'application/json'}
    def register(self,headers,subject=None):
        challenge=json.loads(self.request('POST','/api/auth/challenge','{}',headers)[2])
        token='valid-'+str(uuid.uuid4())+'x'*100
        self.claims[token]={'sub':subject or str(uuid.uuid4()),'name':'Activity test','email':'test@example.com','email_verified':True,'nonce':challenge['nonce']}
        result=self.request('POST','/api/auth/google',json.dumps({'id_token':token}),headers)
        self.assertEqual(result[0],200,result[2]);return json.loads(result[2])['user_id']
    def test_google_required_nonce_replay_and_cross_installation_identity(self):
        one=self.identity()
        self.assertEqual(self.request('POST','/api/activity/register',json.dumps({'name':'Fake','phone':'70000000'}),one)[0],410)
        self.assertEqual(self.request('POST','/api/activity/events',json.dumps(self.batch()),one)[0],401)
        challenge=json.loads(self.request('POST','/api/auth/challenge','{}',one)[2]);token='x'*120
        self.assertEqual(self.request('POST','/api/auth/google',json.dumps({'id_token':token}),one)[0],401)
        self.claims[token]={'sub':'google-subject-1','name':'Verified','email':'test@example.com','email_verified':True,'nonce':'wrong'}
        self.assertEqual(self.request('POST','/api/auth/google',json.dumps({'id_token':token}),one)[0],401)
        self.claims[token]['nonce']=challenge['nonce']
        result=self.request('POST','/api/auth/google',json.dumps({'id_token':token}),one)
        uid=json.loads(result[2])['user_id'];self.assertEqual(result[0],200)
        self.assertEqual(self.request('POST','/api/auth/google',json.dumps({'id_token':token}),one)[0],401)
        two=self.identity();self.assertEqual(self.register(two,'google-subject-1'),uid)
        self.assertEqual(self.request('POST','/api/activity/profile',json.dumps({'name':'Attacker','email':'evil@example.com','phone':'70000000'}),one)[0],200)
        with gateway.activity_db() as c:self.assertEqual(c.execute('SELECT name,email FROM app_users WHERE id=?',(uid,)).fetchone(),('Activity test','test@example.com'))
    def batch(self):
        return {'events':[{'id':str(uuid.uuid4()),'session':str(uuid.uuid4()),'event':'scan_result','occurred':1700000000,'data':{'app_version':'0.8.0','state':'recognized','pin_length':13,'image_width':1000,'image_height':500,'layout':[[10,20,300,40]]}}]}
    def test_user_scope_immutable_events_and_admin_review(self):
        one=self.identity();uid=self.register(one);two=self.identity();other=self.register(two)
        payload=self.batch();body=json.dumps(payload)
        self.assertEqual(self.request('POST','/api/activity/events',body)[0],401)
        self.assertEqual(self.request('POST','/api/activity/events',body,one)[0],200)
        self.assertEqual(self.request('POST','/api/activity/events',body,one)[0],200)
        self.assertEqual(self.request('POST','/api/activity/events',body,two)[0],200)
        payload['events'][0]['data']['state']='failed'
        self.assertEqual(self.request('POST','/api/activity/events',json.dumps(payload),one)[0],409)
        self.assertEqual(self.request('GET','/admin/activity',headers=one)[0],401)
        self.assertEqual(self.request('POST','/admin/activity/review','user='+uid,one)[0],403)
        self.assertEqual(self.request('POST','/api/activity/delete','{}',one)[0],404)
        with gateway.activity_db() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM app_activity WHERE user_id=?',(uid,)).fetchone()[0],1)
            self.assertEqual(c.execute('SELECT installation FROM app_activity WHERE user_id=?',(uid,)).fetchone()[0],one['Authorization'].split()[1].split('.')[0])
            with self.assertRaises(sqlite3.IntegrityError):c.execute('DELETE FROM app_activity WHERE user_id=?',(uid,))
        status,headers,_=self.request('POST','/login','password='+gateway.PASSWORD,{'Origin':gateway.ORIGIN})
        admin={'Origin':gateway.ORIGIN,'Cookie':headers['Set-Cookie'].split(';')[0]}
        page=self.request('GET','/admin/activity?user='+uid,headers=admin)
        self.assertEqual(page[0],200);self.assertIn('Protected scan layout',page[2]);self.assertNotIn(other,page[2])
        self.assertEqual(self.request('POST','/admin/activity/review','user='+uid+'&state=reviewed&note=Checked',admin)[0],303)
        self.assertIn('<option selected>reviewed',self.request('GET','/admin/activity?user='+uid,headers=admin)[2])
        self.assertIn('test@example.com',self.request('GET','/admin/activity?user='+uid,headers=admin)[2])
        self.assertEqual(self.request('POST','/admin/activity/revoke','user='+uid,admin)[0],303)
        self.assertEqual(self.request('POST','/api/activity/events',body,one)[0],401)
        self.assertEqual(self.request('POST','/admin/activity/enable','user='+uid,admin)[0],303)
        self.assertEqual(self.request('POST','/api/activity/events',body,one)[0],200)
        self.assertEqual(self.request('GET','/admin/activity/export?user='+uid,headers=admin)[0],200)
        for key in ('pin','image','password','token'):
            payload=self.batch();payload['events'][0]['data'][key]='secret'
            self.assertEqual(self.request('POST','/api/activity/events',json.dumps(payload),one)[0],400)
        payload=self.batch();payload['events'][0]['data']['action']='PIN 1234 5678 90123'
        self.assertEqual(self.request('POST','/api/activity/events',json.dumps(payload),one)[0],400)
    def test_local_delete_event_preserves_server_records_and_backup(self):
        one=self.identity();uid=self.register(one);payload=self.batch();payload['events'][0]['event']='local_history_cleared'
        self.assertEqual(self.request('POST','/api/activity/events',json.dumps(payload),one)[0],200)
        gateway.activity_backup()
        copies=list((gateway.DATA/'activity-backups').glob('*.sqlite3'));self.assertTrue(copies)
        with sqlite3.connect(copies[0]) as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM app_activity WHERE user_id=?',(uid,)).fetchone()[0],1)
        # A restore needs only the snapshot file, not a WAL sidecar from the host.
        import shutil
        restored=gateway.DATA/'standalone-restored.sqlite3';shutil.copyfile(copies[0],restored)
        with sqlite3.connect(restored) as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM app_activity WHERE user_id=?',(uid,)).fetchone()[0],1)
if __name__=='__main__':
    import unittest;unittest.main()
