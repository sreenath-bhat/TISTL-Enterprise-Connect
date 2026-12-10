import json, re, base64, uuid, datetime, requests, os
from cryptography import x509
from cryptography.x509.oid import NameOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from lxml import etree
from signxml import XMLSigner
from pymongo import MongoClient
env=open('/app/backend/.env').read()
db=MongoClient(re.search(r'MONGO_URL="?([^"\n]+)',env).group(1))[re.search(r'DB_NAME="?([^"\n]+)',env).group(1)]
T=json.load(open('/tmp/tokens.json'))
API=open('/app/frontend/.env').read().split('REACT_APP_BACKEND_URL=')[1].split()[0]
A=requests.Session(); A.headers['Authorization']='Bearer '+T['admin']['token']
key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,"TEST ADFS")]); now=datetime.datetime.now(datetime.timezone.utc)
cert=x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1).not_valid_before(now-datetime.timedelta(days=1)).not_valid_after(now+datetime.timedelta(days=30)).sign(key,hashes.SHA256())
pem=cert.public_bytes(serialization.Encoding.PEM).decode(); kpem=key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption())
r=A.put(API+'/api/sso',json={"enabled":True,"provider":"saml","domains":"samltest-iter11.in","auto_provision":True,"default_role":"member","idp_sso_url":"https://adfs.samltest-iter11.in/adfs/ls/","idp_entity_id":"http://adfs.samltest-iter11.in/adfs/services/trust","idp_cert":pem})
print('put',r.status_code,r.json().get('status'),'idp_cert' in r.json())
sp=A.get(API+'/api/sso').json()['saml_sp']; print(sp)
print('discover',requests.post(API+'/api/public/sso/discover',json={"email":"asha@samltest-iter11.in"}).json())
r=requests.get(API+'/api/sso/saml/start?email=asha@samltest-iter11.in',allow_redirects=False); print('start',r.status_code,r.headers['location'][:60])
relay=re.search(r'RelayState=([^&]+)',r.headers['location']).group(1)
from urllib.parse import unquote
st=db.sso_states.find_one({"_id":unquote(relay)})
def resp(rid, email, aud=sp['entity_id'], iss="http://adfs.samltest-iter11.in/adfs/services/trust", signkey=kpem, signcert=pem):
    ts=lambda d: (now+datetime.timedelta(minutes=d)).strftime('%Y-%m-%dT%H:%M:%SZ')
    aid="_"+uuid.uuid4().hex
    a=f'''<saml:Assertion xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion" ID="{aid}" Version="2.0" IssueInstant="{ts(0)}"><saml:Issuer>{iss}</saml:Issuer><saml:Subject><saml:NameID>{email}</saml:NameID><saml:SubjectConfirmation Method="urn:oasis:names:tc:SAML:2.0:cm:bearer"><saml:SubjectConfirmationData InResponseTo="{rid}" NotOnOrAfter="{ts(5)}" Recipient="{sp['acs_url']}"/></saml:SubjectConfirmation></saml:Subject><saml:Conditions NotBefore="{ts(-1)}" NotOnOrAfter="{ts(5)}"><saml:AudienceRestriction><saml:Audience>{aud}</saml:Audience></saml:AudienceRestriction></saml:Conditions><saml:AttributeStatement><saml:Attribute Name="http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress"><saml:AttributeValue>{email}</saml:AttributeValue></saml:Attribute><saml:Attribute Name="http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name"><saml:AttributeValue>Asha TEST</saml:AttributeValue></saml:Attribute></saml:AttributeStatement></saml:Assertion>'''
    signed=XMLSigner(c14n_algorithm="http://www.w3.org/2001/10/xml-exc-c14n#").sign(etree.fromstring(a),key=signkey,cert=signcert)
    r=etree.fromstring(f'<samlp:Response xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol" ID="_r{uuid.uuid4().hex}" Version="2.0" IssueInstant="{ts(0)}" InResponseTo="{rid}"><samlp:Status><samlp:StatusCode Value="urn:oasis:names:tc:SAML:2.0:status:Success"/></samlp:Status></samlp:Response>')
    r.append(signed); return base64.b64encode(etree.tostring(r)).decode()
def post(rel, b): x=requests.post(API+'/api/sso/saml/acs',data={"SAMLResponse":b,"RelayState":rel},allow_redirects=False); return x.headers.get('location','')[-60:]
def fresh():
    r=requests.get(API+'/api/sso/saml/start?email=asha@samltest-iter11.in',allow_redirects=False); rel=unquote(re.search(r'RelayState=([^&]+)',r.headers['location']).group(1)); return rel, db.sso_states.find_one({"_id":rel})['request_id']
rel,rid=fresh(); print('wrong aud', post(rel, resp(rid,"asha@samltest-iter11.in",aud="https://evil")))
rel,rid=fresh(); print('wrong issuer', post(rel, resp(rid,"asha@samltest-iter11.in",iss="http://evil")))
k2=rsa.generate_private_key(public_exponent=65537,key_size=2048); c2=x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k2.public_key()).serial_number(2).not_valid_before(now-datetime.timedelta(days=1)).not_valid_after(now+datetime.timedelta(days=30)).sign(k2,hashes.SHA256())
rel,rid=fresh(); print('wrong key', post(rel, resp(rid,"asha@samltest-iter11.in",signkey=k2.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()),signcert=c2.public_bytes(serialization.Encoding.PEM).decode())))
rel,rid=fresh(); print('wrong domain', post(rel, resp(rid,"asha@other-iter11.in")))
rel,rid=fresh(); print('bad inresponse', post(rel, resp("_nope","asha@samltest-iter11.in")))
rel,rid=fresh(); good=resp(rid,"asha@samltest-iter11.in"); print('happy', post(rel, good)); print('replay relay', post(rel, good))
u=db.users.find_one({"email":"asha@samltest-iter11.in"}); print('user', u and (u['tenant_id'],u['role'],u.get('sso_subject')))
open('/tmp/saml_uid','w').write(u['user_id'] if u else '')
