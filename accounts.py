"""Instructor accounts. Secrets and password hashes never leave the server."""
from __future__ import annotations
import hashlib
import hmac
import re
import secrets
from pymongo.errors import DuplicateKeyError
from database import now

ITERATIONS = 600_000
EMAIL_RE = re.compile(r'^[^\s@]+@[^\s@]+\.[^\s@]+$')


def normalize_email(email):
    return str(email).strip().casefold()


def secret_matches(provided, expected):
    return bool(expected) and hmac.compare_digest(str(provided).encode('utf-8'),str(expected).encode('utf-8'))


def make_password(password, salt=None, iterations=ITERATIONS):
    if not isinstance(password,str) or not 12<=len(password)<=256:
        raise ValueError('Use a password of 12–256 characters.')
    salt=salt or secrets.token_bytes(16)
    digest=hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'),salt,iterations)
    return {'algorithm':'pbkdf2_sha256','iterations':iterations,'salt':salt.hex(),'hash':digest.hex()}


def verify_password(password, stored):
    try:
        if not isinstance(password,str) or not 12<=len(password)<=256: return False
        if stored.get('algorithm')!='pbkdf2_sha256': return False
        rounds=int(stored['iterations'])
        if not 100_000<=rounds<=2_000_000: return False
        salt=bytes.fromhex(stored['salt'])
        digest=hashlib.pbkdf2_hmac('sha256',password.encode('utf-8'),salt,rounds)
        return hmac.compare_digest(digest,bytes.fromhex(stored['hash']))
    except (ValueError,TypeError,KeyError,AttributeError): return False


def register_instructor(db, name, email, password):
    name=str(name).strip(); email=normalize_email(email)
    if not name or len(name)>120: raise ValueError('Enter your name (up to 120 characters).')
    if len(email)>254 or not EMAIL_RE.fullmatch(email): raise ValueError('Enter a valid email address.')
    credentials=make_password(password)
    try:
        return db.instructors.insert_one({'name':name,'email':email,'credentials':credentials,'created_at':now(),'active':True}).inserted_id
    except DuplicateKeyError as exc:
        raise ValueError('An account with that email already exists. Sign in instead.') from exc


def authenticate_instructor(db,email,password):
    if len(str(email))>254 or not 12<=len(str(password))<=256: return None
    user=db.instructors.find_one({'email':normalize_email(email),'active':True})
    # Comparable cost for an unknown email and a wrong password.
    dummy={'algorithm':'pbkdf2_sha256','iterations':ITERATIONS,'salt':'00'*16,'hash':'00'*32}
    ok=verify_password(password,user['credentials'] if user else dummy)
    return {'_id':user['_id'],'name':user['name'],'email':user['email']} if user and ok else None
