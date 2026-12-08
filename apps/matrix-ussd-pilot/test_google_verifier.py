"""Real signatures through Google's verifier with local test certificates; no live Google account."""
import json,pathlib,subprocess,tempfile,time,unittest
from unittest.mock import patch
from google.auth import crypt,jwt
import server
import web_companion
from types import SimpleNamespace

class GoogleVerifierTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory=tempfile.TemporaryDirectory();root=pathlib.Path(cls.directory.name)
        key=root/'key.pem';cert=root/'cert.pem'
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(key),'-out',str(cert),'-days','1','-subj','/CN=isolated-test'],check=True,capture_output=True)
        cls.signer=crypt.RSASigner.from_string(key.read_bytes(),key_id='local-test')
        cls.certificate=cert.read_text()
    @classmethod
    def tearDownClass(cls):cls.directory.cleanup()
    def token(self,**changes):
        now=int(time.time())
        claims={'iss':'https://accounts.google.com','aud':'123.apps.googleusercontent.com','sub':'verified-subject','email':'test@example.com','email_verified':True,'iat':now,'exp':now+300,'nonce':'a'*43}
        claims.update(changes);return jwt.encode(self.signer,claims).decode()
    def verify(self,token):
        server.GOOGLE_CERT_CACHE.clear()
        class Reply:status=200;data=json.dumps({'local-test':self.certificate}).encode()
        with patch.object(server,'GOOGLE_CLIENT_ID','123.apps.googleusercontent.com'),patch('google.auth.transport.requests.Request',return_value=lambda *a,**kw:Reply()):return server.verify_google_token(token)
    def test_valid_signature_and_claims(self):self.assertEqual(self.verify(self.token())['sub'],'verified-subject')
    def test_wrong_audience_issuer_expiry_and_unverified_email_rejected(self):
        for changes in ({'aud':'other.apps.googleusercontent.com'},{'iss':'https://attacker.example'},{'exp':int(time.time())-100},{'email_verified':False}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):self.verify(self.token(**changes))
    def test_forged_signature_rejected(self):
        token=self.token();parts=token.split('.');parts[2]=('A' if parts[2][0]!='A' else 'B')+parts[2][1:]
        with self.assertRaises(ValueError):self.verify('.'.join(parts))
    def test_malformed_token_rejected_without_google_request(self):
        with patch('google.auth.transport.requests.Request') as request,self.assertRaises(ValueError):server.verify_google_token('invalid-token-'+'a'*120)
        request.assert_not_called()
    def test_public_keys_are_cached_while_signatures_still_verified(self):
        server.GOOGLE_CERT_CACHE.clear()
        class Reply:status=200;headers={'Cache-Control':'public, max-age=3600'};data=json.dumps({'local-test':self.certificate}).encode()
        with patch.object(server,'GOOGLE_CLIENT_ID','123.apps.googleusercontent.com'),patch('google.auth.transport.requests.Request') as factory:
            request=factory.return_value;request.return_value=Reply()
            self.assertEqual(server.verify_google_token(self.token())['sub'],'verified-subject')
            self.assertEqual(server.verify_google_token(self.token())['sub'],'verified-subject')
            self.assertEqual(request.call_count,1)
    def test_firebase_google_subject_and_freshness(self):
        now=int(time.time())
        claims={'iss':'https://securetoken.google.com/mxussd','aud':'mxussd','sub':'firebase-uid','email':'test@example.com','email_verified':True,'iat':now,'exp':now+300,'auth_time':now,'firebase':{'sign_in_provider':'google.com','identities':{'google.com':['verified-google-subject']}}}
        class Reply:status=200;data=json.dumps({'local-test':self.certificate}).encode()
        def verify(value):
            server.GOOGLE_CERT_CACHE.clear()
            token=jwt.encode(self.signer,value).decode()
            with patch('google.auth.transport.requests.Request',return_value=lambda *a,**kw:Reply()):return web_companion.verify_firebase_token(token,SimpleNamespace(**vars(server)),now)
        self.assertEqual(verify(claims)['sub'],'verified-google-subject')
        for changes in ({'iss':'https://securetoken.google.com/another-project'},{'aud':'another-project'},{'auth_time':now-600},{'email_verified':False},{'firebase':{'sign_in_provider':'password','identities':{'google.com':['verified-google-subject']}}}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):verify({**claims,**changes})
if __name__=='__main__':unittest.main()
