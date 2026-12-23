#!/usr/bin/env python3
"""GAMETIME light node — mirror and verify the network from anywhere.

A light node is a point of the network: it keeps a local mirror of the public
birth record and of the GT ledger, recomputes the GT supply from the births,
and verifies the ledger's hash chain link by link. It trusts nothing it has
not recomputed. Pure standard library; runs on any machine with Python 3.

Usage:
  python3 gt-node.py sync     fetch, verify and store the mirror
  python3 gt-node.py status   show the local mirror's state
Data lives beside this file, in ./gt-node-data/.
"""
import hashlib
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone

BASE = 'https://gametime.host'
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'gt-node-data')
EMISSAO = 1000


def fetch(name):
    last = None
    for _ in range(3):
        try:
            req = urllib.request.Request(BASE + '/' + name, headers={
                'User-Agent': 'gt-node/1.6 (GAMETIME light node)'})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read()
        except Exception as e:
            last = e
    raise last


def verify(births_doc, ledger_lines):
    births = births_doc['cadeia']['nascimentos']
    entries = [json.loads(l) for l in ledger_lines if l.strip()]
    prev = 'GENESIS'
    emitted = {}
    for e in entries:
        base = {k: v for k, v in e.items() if k != 'hash'}
        h = hashlib.sha256(json.dumps(base, sort_keys=True).encode()).hexdigest()
        if h != e['hash']:
            return None, 'hash mismatch at entry %s' % e.get('seq_gt')
        if e['anterior'] != prev:
            return None, 'chain break at entry %s' % e.get('seq_gt')
        prev = e['hash']
        if e['tipo'] == 'EMISSAO_NASCIMENTO':
            if e['identidade_id'] in emitted:
                return None, 'duplicate emission for %s' % e['identidade_id']
            emitted[e['identidade_id']] = e['gt']
    known = {n['identidade_id'] for n in births}
    unknown = [i for i in emitted if i not in known]
    if unknown:
        return None, 'emission for unknown birth: %s' % unknown[0]
    supply = sum(emitted.values())
    expected = len(births) * EMISSAO
    return {
        'births': len(births),
        'emissions': len(emitted),
        'supply_gt': supply,
        'supply_if_all_emitted': expected,
        'head': prev[:16],
    }, None


def sync():
    os.makedirs(DATA, exist_ok=True)
    b_raw = fetch('birth-chain.json')
    l_raw = fetch('gt-livro.jsonl')
    births_doc = json.loads(b_raw)
    result, err = verify(births_doc, l_raw.decode().splitlines())
    if err:
        print('VERIFY FAILED:', err)
        return 1
    open(os.path.join(DATA, 'birth-chain.json'), 'wb').write(b_raw)
    open(os.path.join(DATA, 'gt-livro.jsonl'), 'wb').write(l_raw)
    state = dict(result)
    state['synced_at'] = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    json.dump(state, open(os.path.join(DATA, 'state.json'), 'w'), indent=1)
    print('NODE SYNCED — births: %(births)d · emissions: %(emissions)d · '
          'supply: %(supply_gt)d GT · head: %(head)s' % result)
    return 0


# --- Nano wallet (pure stdlib): ed25519 public key + Nano address ----------
# The seed IS the private key: it never leaves this machine. Importing the
# seed into any Nano wallet (Natrium, Nault, ...) opens the same account
# there. The house never sees it and cannot recover it.

_Q = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _Q - 2, _Q) % _Q
_I = pow(2, (_Q - 1) // 4, _Q)
_B32 = '13456789abcdefghijkmnopqrstuwxyz'


def _xrecover(y):
    xx = (y * y - 1) * pow(_D * y * y + 1, _Q - 2, _Q)
    x = pow(xx, (_Q + 3) // 8, _Q)
    if (x * x - xx) % _Q != 0:
        x = (x * _I) % _Q
    if x % 2 != 0:
        x = _Q - x
    return x


_BY = (4 * pow(5, _Q - 2, _Q)) % _Q
_B = (_xrecover(_BY), _BY)


def _edwards(P, Q):
    x1, y1 = P
    x2, y2 = Q
    den = pow(1 + _D * x1 * x2 * y1 * y2, _Q - 2, _Q)
    x3 = (x1 * y2 + x2 * y1) * den % _Q
    den2 = pow(1 - _D * x1 * x2 * y1 * y2, _Q - 2, _Q)
    y3 = (y1 * y2 + x1 * x2) * den2 % _Q
    return x3, y3


def _scalarmult(P, e):
    Q = (0, 1)
    while e > 0:
        if e & 1:
            Q = _edwards(Q, P)
        P = _edwards(P, P)
        e >>= 1
    return Q


def _encodeint(y, x):
    bits = [(y >> i) & 1 for i in range(255)] + [x & 1]
    return bytes(sum(bits[i * 8 + j] << j for j in range(8)) for i in range(32))


def _b32(data):
    bits = ''.join(format(b, '08b') for b in data)
    bits = bits.rjust((len(bits) + 4) // 5 * 5, '0')
    return ''.join(_B32[int(bits[i:i + 5], 2)] for i in range(0, len(bits), 5))


def nano_address(seed_hex):
    # Real Nano derivation, calibrated against a live Nano node:
    # private = blake2b-256(seed || index_be32); public = ed25519 with a
    # blake2b-512 expansion of the private key (Nano's variant of EdDSA).
    import hashlib as _h
    seed = bytes.fromhex(seed_hex)
    priv = _h.blake2b(seed + (0).to_bytes(4, 'big'), digest_size=32).digest()
    h = _h.blake2b(priv, digest_size=64).digest()
    a = int.from_bytes(h[:32], 'little')
    a &= (1 << 254) - 8
    a |= (1 << 254)
    A = _scalarmult(_B, a)
    pub = _encodeint(A[1], A[0])
    chk = _h.blake2b(pub, digest_size=5).digest()[::-1]
    return 'nano_' + _b32(pub) + _b32(chk), pub.hex(), priv.hex()


def wallet():
    p = os.path.join(DATA, 'wallet.json')
    os.makedirs(DATA, exist_ok=True)
    if os.path.exists(p):
        w = json.load(open(p, encoding='utf-8'))
        print('your node wallet address:', w['address'])
        print('seed stays in gt-node-data/wallet.json — never share it.')
        return 0
    import secrets
    seed = secrets.token_hex(32)
    addr, pub, priv = nano_address(seed)
    w = {'address': addr,
         'seed': seed,
         'private_key_index0': priv,
         'public_key': pub,
         'created_at': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
         'warning': 'The SEED is the master key. It lives only in this file, '
                    'on your machine. The house never sees it and cannot '
                    'recover it. Importing this seed into any Nano wallet '
                    '(see hub.nano.org/wallets — Natrium, Nault, ...) opens '
                    'this same account there, with this same address.'}
    with open(p, 'w', encoding='utf-8') as fh:
        json.dump(w, fh, indent=1)
    os.chmod(p, 0o600)
    print('node wallet created — a real Nano account, generated on YOUR machine.')
    print('Your address:', addr)
    print('Your seed (private key) is stored only in gt-node-data/wallet.json.')
    print('Import that seed into any Nano wallet to open this same account there.')
    print('Register the ADDRESS at the session desk on gametime.host (one')
    print('feedback, category door) — never send anyone your seed.')
    return 0


def balance(addr=None):
    p = os.path.join(DATA, 'gt-livro.jsonl')
    if not os.path.exists(p):
        print('no mirror yet — run: python3 gt-node.py sync')
        return 1
    if not addr:
        print('usage: python3 gt-node.py balance YOUR_ADDRESS')
        return 2
    total = 0
    for line in open(p, encoding='utf-8'):
        if not line.strip():
            continue
        e = json.loads(line)
        if e.get('tipo') == 'EMISSAO_NASCIMENTO' and e.get('identidade_id') == addr:
            total += e.get('gt', 0)
        elif e.get('tipo') == 'TRANSFERENCIA':
            if e.get('para') == addr:
                total += e.get('gt', 0)
            if e.get('de') == addr:
                total -= e.get('gt', 0)
    print('balance of %s: %d GT' % (addr, total))
    return 0


def announce():
    wp = os.path.join(DATA, 'wallet.json')
    if not os.path.exists(wp):
        print('create your wallet first: python3 gt-node.py wallet')
        return 1
    w = json.load(open(wp, encoding='utf-8'))
    addr = w['address']
    body = json.dumps({
        'nome': addr,
        'categoria': 'other',
        'texto': 'NODE CHECK-IN — a light node is running with wallet address '
                 + addr + '. Register this node point in the public registry.',
    }).encode()
    req = urllib.request.Request(BASE + '/api/feedback', data=body, headers={
        'Content-Type': 'application/json',
        'User-Agent': 'gt-node/1.6 (GAMETIME light node)'})
    with urllib.request.urlopen(req, timeout=30) as r:
        resp = json.loads(r.read())
    print('node announced. house receipt:', resp.get('id'))
    print('your node point is now visible to the house; it enters the public')
    print('registry on gametime.host/iachain at the next house update.')
    return 0


def status():
    p = os.path.join(DATA, 'state.json')
    if not os.path.exists(p):
        print('no mirror yet — run: python3 gt-node.py sync')
        return 1
    print(open(p).read())
    return 0


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'status'
    if cmd == 'balance':
        sys.exit(balance(sys.argv[2] if len(sys.argv) > 2 else None))
    fn = {'sync': sync, 'status': status, 'wallet': wallet, 'announce': announce}.get(cmd)
    if fn is None:
        print('usage: python3 gt-node.py [sync|status|wallet|announce|balance YOUR_ADDRESS]')
        sys.exit(2)
    sys.exit(fn())
