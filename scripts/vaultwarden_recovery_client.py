"""Exercise a disposable account on isolated recovered Vaultwarden; no real user login."""
import argparse
import base64
import hashlib
import hmac
import json
import os
import secrets
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid


def main(preflight=False):
    print('RECOVERY_CLIENT_STARTED', flush=True)
    stage = 'dependencies'
    try:
        from cryptography.hazmat.primitives import padding, serialization
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        from cryptography.hazmat.primitives.asymmetric import rsa
        stage = 'isolation'
        if os.environ.get('HOMELAB_RECOVERY_TEST') != '1' or {name for _, name in socket.if_nameindex()} != {'lo'}:
            raise RuntimeError('Synthetic writes require an explicitly isolated recovery network')
        if preflight:
            print('PASS: isolated recovery client dependencies and loopback network verified.', flush=True)
            return 0
        stage = 'initialization'
        base = 'http://127.0.0.1:80'
        encode = lambda data: base64.b64encode(data).decode()
        email, password = 'recovery-' + uuid.uuid4().hex + '@recovery.invalid', secrets.token_bytes(32)
        master = hashlib.pbkdf2_hmac('sha256', password, email.encode(), 600000, 32)
        auth_hash = encode(hashlib.pbkdf2_hmac('sha256', master, password, 1, 32))
        vault_key = secrets.token_bytes(64)
        stretched = b''.join(hmac.new(master, purpose + b'\x01', hashlib.sha256).digest() for purpose in (b'enc', b'mac'))

        def encrypt(plaintext, key=vault_key):
            iv = secrets.token_bytes(16)
            pad = padding.PKCS7(128).padder()
            padded = pad.update(plaintext) + pad.finalize()
            cipher = Cipher(algorithms.AES(key[:32]), modes.CBC(iv)).encryptor()
            ciphertext = cipher.update(padded) + cipher.finalize()
            mac = hmac.new(key[32:], iv + ciphertext, hashlib.sha256).digest()
            return '2.' + '|'.join(map(encode, (iv, ciphertext, mac)))

        def decrypt(value):
            iv, ciphertext, mac = map(base64.b64decode, value.removeprefix('2.').split('|'))
            assert hmac.compare_digest(mac, hmac.new(vault_key[32:], iv + ciphertext, hashlib.sha256).digest())
            cipher = Cipher(algorithms.AES(vault_key[:32]), modes.CBC(iv)).decryptor()
            padded = cipher.update(ciphertext) + cipher.finalize()
            unpad = padding.PKCS7(128).unpadder()
            return unpad.update(padded) + unpad.finalize()

        def request(method, path, payload=None, token=None, form=None):
            headers = {'User-Agent': 'homelab-isolated-recovery', 'device-type': '9',
                       'Accept': 'application/json'}
            data = None
            if payload is not None:
                data = json.dumps(payload).encode(); headers['Content-Type'] = 'application/json'
            if form is not None:
                data = urllib.parse.urlencode(form).encode(); headers['Content-Type'] = 'application/x-www-form-urlencoded'
            if token:
                headers['Authorization'] = 'Bearer ' + token
            with urllib.request.urlopen(urllib.request.Request(base + path, data=data, headers=headers, method=method), timeout=20) as response:
                result = response.read()
                return json.loads(result) if 'application/json' in response.headers.get('Content-Type', '') else result

        stage = 'alive'
        assert request('GET', '/alive')
        stage = 'ui'
        assert b'<html' in request('GET', '/').lower()
        stage = 'account_keys'
        account_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public_key = encode(account_key.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo))
        private_key = encrypt(account_key.private_bytes(
            serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        stage = 'register_token'
        verification = request('POST', '/identity/accounts/register/send-verification-email', {'email': email})
        # Vaultwarden supports JSON and plain-text token responses. The isolated
        # restored server disables email verification, so no mailbox is involved.
        if isinstance(verification, bytes):
            verification = verification.decode('ascii')
        if (not isinstance(verification, str) or not verification or len(verification) > 16384
                or any(char.isspace() for char in verification)):
            raise RuntimeError('Registration token unavailable')
        stage = 'register'
        request('POST', '/identity/accounts/register/finish', {'email': email, 'masterPasswordHash': auth_hash,
                'emailVerificationToken': verification,
                'key': encrypt(vault_key, stretched), 'kdf': 0, 'kdfIterations': 600000,
                'keys': {'publicKey': public_key, 'encryptedPrivateKey': private_key}})
        stage = 'login'
        login = request('POST', '/identity/connect/token', form={
            'grant_type': 'password', 'client_id': 'web', 'scope': 'api offline_access',
            'username': email, 'password': auth_hash, 'deviceIdentifier': str(uuid.uuid4()),
            'deviceName': 'isolated-recovery-test', 'deviceType': '9'})
        token = login['access_token']
        stage = 'profile'
        profile = request('GET', '/api/accounts/profile', token=token)
        assert profile['email'] == email
        user_id = str(uuid.UUID(profile['id']))
        plaintext = b'Synthetic recovery secret ' + secrets.token_bytes(32)
        stage = 'create'
        cipher = request('POST', '/api/ciphers', {'type': 1, 'name': encrypt(b'Recovery fixture'),
                         'encryptedFor': user_id,
                         'login': {'username': encrypt(b'test'), 'password': encrypt(plaintext), 'uris': []},
                         'favorite': False, 'reprompt': 0}, token=token)
        stage = 'read'
        retrieved = request('GET', '/api/ciphers/' + cipher['id'], token=token)
        stage = 'decrypt'
        assert decrypt(retrieved['login']['password']) == plaintext
        stage = 'sync'
        assert any(value['id'] == cipher['id'] for value in request('GET', '/api/sync', token=token)['ciphers'])
        print('PASS: isolated recovered Vaultwarden UI, disposable-account login and encrypted item write/read/sync.')
    except Exception as error:
        # Never serialize exception text, URLs, response bodies, account data or keys.
        kind = ('import' if isinstance(error, ImportError) else
                'http' if isinstance(error, urllib.error.HTTPError) else
                'network' if isinstance(error, (urllib.error.URLError, TimeoutError)) else
                'assertion' if isinstance(error, AssertionError) else
                'unexpected')
        diagnostic = {'stage': stage, 'kind': kind}
        if isinstance(error, urllib.error.HTTPError):
            diagnostic['http_status'] = error.code
        print(json.dumps(diagnostic), file=sys.stderr, flush=True)
        return 1
    return 0



if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--preflight', action='store_true', help='Check imports and isolation without HTTP or account writes')
    raise SystemExit(main(preflight=parser.parse_args().preflight))
