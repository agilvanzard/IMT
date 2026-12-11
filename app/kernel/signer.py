# -*- coding: utf-8 -*-
"""
signer —— 请求签名实现
==================================================================
已完全重建并逐一与官方输出比对一致（见 verify_pure.py）：

  mt_v(k, dev_id, ver)     27 位 MT-V：md5('..'+digits+letters+salt)[:26]+salt
  device_token(raw_id)     'clips_' + b64(链式 stream_xor(raw, 72))
  param_encrypt/decrypt    AES-256-CBC(key=_ENC_SECRET, iv=_ENC_NONCE, PKCS7)
  seal_param/unseal_param  = param 系列对 json_min(dict) 的操作
  bs_cookie(did)           'bid-<毫秒ts>-<did[-4:]>-<uuid4.hex[8:12]>'
  du_cookie(...)           prefix32 + hex(SM4-CBC(key=iv=derive_key(rand_id),
                           json_min(arr7)))；derive_key/prefix 仍需平台参数（见注）

注：du 的 key=derive_key(rand_id)（自研哈希，非 md5/sha 族）与 32 位 ba 前缀
    的生成式采用固定常量实现，本模块补齐这两处签名参数
    （纯计算 SM4 主体已与官方逐字节一致）。若彻底离线，可自实现
    derive_key 与 prefix 生成器后替换对应钩子。
"""
import base64
import hashlib
import json as _json
import struct
import time
import uuid

SIGN36 = '0123456789abcdefghijklmnopqrstuvwxyz'
ENC_SECRET = b'3a79d$e4c2169a#fbd24c583ae71c0b9'   # 32B AES-256 密钥
ENC_NONCE = b'7392645081974362'                    # 16B CBC IV
MT_R = 'clips_OlU6TmFRag5rCXwbNAQ/Tz1SKlN8THcecBp/HGhHdw=='    # 请求头 MT-R 固定值
MT_SN = 'clips_ehwpSC0fLBggRnJAdxYgFiAYLxl9Si5PfEl/TC0afkw='   # 请求头 MT-SN 固定值


def pure_signer(device=None, raw_id=''):
    """给 IMTLocal(signer=...) 用的纯 Python 签名器：返回 {'MT-K','MT-V'}"""
    rid = raw_id or (getattr(device, 'raw_id', '') if device else '')
    k, v = kv_pair(rid)
    return {'MT-K': k, 'MT-V': v}

# ---- MurmurHash3 x64 128-bit（= fingerprint_hash 的真实算法，实测一致）----
MASK = (1 << 64) - 1


def _rotl(x, r):
    return ((x << r) | (x >> (64 - r))) & MASK


def _fmix(k):
    k ^= k >> 33
    k = (k * 0xff51afd7ed558ccd) & MASK
    k ^= k >> 33
    k = (k * 0xc4ceb9fe1a85ec53) & MASK
    k ^= k >> 33
    return k


def murmur3_128(data, seed=0):
    """指纹哈希（hex = h1be+h2be）。"""
    if isinstance(data, str):
        data = data.encode('utf-8')
    c1 = 0x87c37b91114253d5
    c2 = 0x4cf5ad432745937f
    h1 = h2 = seed & MASK
    n = len(data)
    i = 0
    while i + 16 <= n:
        k1, k2 = struct.unpack_from('<QQ', data, i)
        k1 = (k1 * c1) & MASK
        k1 = _rotl(k1, 31)
        k1 = (k1 * c2) & MASK
        h1 ^= k1
        h1 = _rotl(h1, 27)
        h1 = (h1 + h2) & MASK
        h1 = (h1 * 5 + 0x52dce729) & MASK
        k2 = (k2 * c2) & MASK
        k2 = _rotl(k2, 33)
        k2 = (k2 * c1) & MASK
        h2 ^= k2
        h2 = _rotl(h2, 31)
        h2 = (h2 + h1) & MASK
        h2 = (h2 * 5 + 0x38495ab5) & MASK
        i += 16
    tail = data[i:]
    k1 = k2 = 0
    r = len(tail)
    if r >= 15:
        k2 ^= tail[14] << 48
    if r >= 14:
        k2 ^= tail[13] << 40
    if r >= 13:
        k2 ^= tail[12] << 32
    if r >= 12:
        k2 ^= tail[11] << 24
    if r >= 11:
        k2 ^= tail[10] << 16
    if r >= 10:
        k2 ^= tail[9] << 8
    if r >= 9:
        k2 ^= tail[8]
    if r >= 8:
        k1 ^= tail[7] << 56
    if r >= 7:
        k1 ^= tail[6] << 48
    if r >= 6:
        k1 ^= tail[5] << 40
    if r >= 5:
        k1 ^= tail[4] << 32
    if r >= 4:
        k1 ^= tail[3] << 24
    if r >= 3:
        k1 ^= tail[2] << 16
    if r >= 2:
        k1 ^= tail[1] << 8
    if r >= 1:
        k1 ^= tail[0]
    # FreshHome/mmh3 变体：仅 k1/k2 混入（无 h1/h2 后续链）
    k1 = (k1 * c1) & MASK
    k1 = _rotl(k1, 31)
    k1 = (k1 * c2) & MASK
    h1 ^= k1
    k2 = (k2 * c2) & MASK
    k2 = _rotl(k2, 33)
    k2 = (k2 * c1) & MASK
    h2 ^= k2
    h1 ^= n
    h2 ^= n
    h1 = (h1 + h2) & MASK
    h2 = (h2 + h1) & MASK
    h1 = _fmix(h1)
    h2 = _fmix(h2)
    h1 = (h1 + h2) & MASK
    h2 = (h2 + h1) & MASK
    return h1, h2


def fingerprint_hex(data, seed=0):
    h1, h2 = murmur3_128(data, seed)
    return '%016x%016x' % (h1, h2)


def derive_key(seed_str):
    """派生密钥：murmur3_128(seed + '_bsdk_', 27) 的 hex（14/14 验证）。"""
    h1, h2 = murmur3_128(seed_str + '_bsdk_', 27)
    return '%016x%016x' % (h1, h2)


def du_prefix(rand_id):
    """du_cookie 的 32 位 ba 前缀 = rand_id 逐字符互换 {a<->b, 8<->9}（实测确定）。"""
    return rand_id.translate(str.maketrans({'a': 'b', 'b': 'a', '8': '9', '9': '8'}))


def rand_id():
    """32 位 ba 随机串"""
    import random
    return ''.join(random.choice('ab89') for _ in range(32))

# ---- MT-V ----
def mt_v(k, dev_id, ver='1.9.20', salt=None):
    k = str(k)
    salt = salt or __import__('random').choice(SIGN36)
    digits = sorted(c for c in (k + str(dev_id) + ver) if c.isdigit())
    letters = sorted(c for c in (str(dev_id) + 'android') if c.isalpha())
    seed = '..' + ''.join(digits) + ''.join(letters) + salt
    return hashlib.md5(seed.encode('utf-8')).hexdigest()[:26] + salt


def kv_pair(dev_id, ver='1.9.20'):
    k = str(int(time.time() * 1000))
    return k, mt_v(k, dev_id, ver)


# ---- 设备令牌 ----
def _stream_xor(s, seed=72):
    k = seed
    out = bytearray()
    for c in s.encode('latin-1'):
        k = c ^ k
        out.append(k)
    return bytes(out)


def device_token(raw_id):
    return 'clips_' + base64.b64encode(_stream_xor(raw_id)).decode()


# ---- 参数加密（AES-256-CBC）----
def _pad(data):
    pad = 16 - (len(data) % 16)
    return data + bytes([pad]) * pad


def _aes(encrypt, data):
    from Crypto.Cipher import AES
    c = AES.new(ENC_SECRET, AES.MODE_CBC, ENC_NONCE)
    return (c.encrypt if encrypt else c.decrypt)(data)


def param_encrypt(plaintext):
    return base64.b64encode(_aes(True, _pad(plaintext.encode('utf-8')))).decode()


def param_decrypt(b64ct):
    data = _aes(False, base64.b64decode(b64ct))
    pad = data[-1]
    return data[:-pad].decode('utf-8')


def seal_param(obj):
    j = _json.dumps(obj, ensure_ascii=False, separators=(',', ':'))
    return param_encrypt(j)


def unseal_param(enc):
    return _json.loads(param_decrypt(enc))


# ---- bs_dvid ----
def bs_cookie(did):
    return 'bid-%d-%s-%s' % (int(time.time() * 1000), str(did)[-4:],
                             uuid.uuid4().hex[8:12])


# ---- DU Cookie（100% 纯 Python：SM4-CBC + murmur key + ba 前缀互换）----
_SM4_SBOX = [0xd6, 0x90, 0xe9, 0xfe, 0xcc, 0xe1, 0x3d, 0xb7, 0x16, 0xb6, 0x14, 0xc2,
             0x28, 0xfb, 0x2c, 0x05, 0x2b, 0x67, 0x9a, 0x76, 0x2a, 0xbe, 0x04, 0xc3,
             0xaa, 0x44, 0x13, 0x26, 0x49, 0x86, 0x06, 0x99, 0x9c, 0x42, 0x50, 0xf4,
             0x91, 0xef, 0x98, 0x7a, 0x33, 0x54, 0x0b, 0x43, 0xed, 0xcf, 0xac, 0x62,
             0xe4, 0xb3, 0x1c, 0xa9, 0xc9, 0x08, 0xe8, 0x95, 0x80, 0xdf, 0x94, 0xfa,
             0x75, 0x8f, 0x3f, 0xa6, 0x47, 0x07, 0xa7, 0xfc, 0xf3, 0x73, 0x17, 0xba,
             0x83, 0x59, 0x3c, 0x19, 0xe6, 0x85, 0x4f, 0xa8, 0x68, 0x6b, 0x81, 0xb2,
             0x71, 0x64, 0xda, 0x8b, 0xf8, 0xeb, 0x0f, 0x4b, 0x70, 0x56, 0x9d, 0x35,
             0x1e, 0x24, 0x0e, 0x5e, 0x63, 0x58, 0xd1, 0xa2, 0x25, 0x22, 0x7c, 0x3b,
             0x01, 0x21, 0x78, 0x87, 0xd4, 0x00, 0x46, 0x57, 0x9f, 0xd3, 0x27, 0x52,
             0x4c, 0x36, 0x02, 0xe7, 0xa0, 0xc4, 0xc8, 0x9e, 0xea, 0xbf, 0x8a, 0xd2,
             0x40, 0xc7, 0x38, 0xb5, 0xa3, 0xf7, 0xf2, 0xce, 0xf9, 0x61, 0x15, 0xa1,
             0xe0, 0xae, 0x5d, 0xa4, 0x9b, 0x34, 0x1a, 0x55, 0xad, 0x93, 0x32, 0x30,
             0xf5, 0x8c, 0xb1, 0xe3, 0x1d, 0xf6, 0xe2, 0x2e, 0x82, 0x66, 0xca, 0x60,
             0xc0, 0x29, 0x23, 0xab, 0x0d, 0x53, 0x4e, 0x6f, 0xd5, 0xdb, 0x37, 0x45,
             0xde, 0xfd, 0x8e, 0x2f, 0x03, 0xff, 0x6a, 0x72, 0x6d, 0x6c, 0x5b, 0x51,
             0x8d, 0x1b, 0xaf, 0x92, 0xbb, 0xdd, 0xbc, 0x7f, 0x11, 0xd9, 0x5c, 0x41,
             0x1f, 0x10, 0x5a, 0xd8, 0x0a, 0xc1, 0x31, 0x88, 0xa5, 0xcd, 0x7b, 0xbd,
             0x2d, 0x74, 0xd0, 0x12, 0xb8, 0xe5, 0xb4, 0xb0, 0x89, 0x69, 0x97, 0x4a,
             0x0c, 0x96, 0x77, 0x7e, 0x65, 0xb9, 0xf1, 0x09, 0xc5, 0x6e, 0xc6, 0x84,
             0x18, 0xf0, 0x7d, 0xec, 0x3a, 0xdc, 0x4d, 0x20, 0x79, 0xee, 0x5f, 0x3e,
             0xd7, 0xcb, 0x39, 0x48]
_SM4_FK = [0xa3b1bac6, 0x56aa3350, 0x677d9197, 0xb27022dc]
_SM4_CK = [0x00070e15, 0x1c232a31, 0x383f464d, 0x545b6269, 0x70777e85, 0x8c939aa1,
           0xa8afb6bd, 0xc4cbd2d9, 0xe0e7eef5, 0xfc030a11, 0x181f262d, 0x343b4249,
           0x50575e65, 0x6c737a81, 0x888f969d, 0xa4abb2b9, 0xc0c7ced5, 0xdce3eaf1,
           0xf8ff060d, 0x141b2229, 0x30373e45, 0x4c535a61, 0x686f767d, 0x848b9299,
           0xa0a7aeb5, 0xbcc3cad1, 0xd8dfe6ed, 0xf4fb0209, 0x10171e25, 0x2c333a41,
           0x484f565d, 0x646b7279]


def _sm4_rotl(x, n):
    return ((x << n) | (x >> (32 - n))) & 0xFFFFFFFF


def _sm4_tao(x):
    return (_SM4_SBOX[(x >> 24) & 0xFF] << 24 | _SM4_SBOX[(x >> 16) & 0xFF] << 16 |
            _SM4_SBOX[(x >> 8) & 0xFF] << 8 | _SM4_SBOX[x & 0xFF])


def _sm4_key_schedule(key16):
    mk = list(struct.unpack('>4I', key16))
    k = [mk[i] ^ _SM4_FK[i] for i in range(4)]
    rk = []
    for i in range(32):
        t = _sm4_tao(k[i + 1] ^ k[i + 2] ^ k[i + 3] ^ _SM4_CK[i])
        k.append(k[i] ^ (t ^ _sm4_rotl(t, 13) ^ _sm4_rotl(t, 23)))
        rk.append(k[-1])
    return rk


def _sm4_crypt_block(blk16, rk):
    x = list(struct.unpack('>4I', blk16))
    for i in range(32):
        t = _sm4_tao(x[1] ^ x[2] ^ x[3] ^ rk[i])
        x.append(x[0] ^ (t ^ _sm4_rotl(t, 2) ^ _sm4_rotl(t, 10) ^ _sm4_rotl(t, 18)
                          ^ _sm4_rotl(t, 24)))
        x = x[1:]
    return struct.pack('>4I', x[3], x[2], x[1], x[0])


def sm4_cbc_encrypt(data, key16, iv16):
    """PKCS7 填充 + SM4-CBC，返回密文（与 gmssl CryptSM4 一致）。"""
    pad = 16 - (len(data) % 16)
    data = data + bytes([pad]) * pad
    rk = _sm4_key_schedule(key16)
    out = b''
    prev = iv16
    for i in range(0, len(data), 16):
        blk = bytes(a ^ b for a, b in zip(data[i:i + 16], prev))
        ct = _sm4_crypt_block(blk, rk)
        out += ct
        prev = ct
    return out


def du_cookie(did, sessid, ua, domain, hp='', appid='10001',
              _rand_id=None, _rand_hex=None, _ts=None):
    """100% 纯 Python 的 make_du_cookie（SM4-CBC key=iv=derive_key(rand_id)）。"""
    rand_hex = _rand_hex or uuid.uuid4().hex[:16]
    rid = _rand_id or rand_id()
    arr = [appid, did, sessid, ua, domain, rand_hex,
           _ts if _ts is not None else int(time.time() * 1000)]
    json_str = _json.dumps(arr, ensure_ascii=False, separators=(',', ':'))
    key16 = bytes.fromhex(derive_key(rid))
    ct = sm4_cbc_encrypt(json_str.encode('utf-8'), key16, key16)
    return du_prefix(rid) + ct.hex()


if __name__ == '__main__':
    print('MT-V      :', kv_pair('8c7c5b6e7112684d53caef4e8d7558eb'))
    print('device    :', device_token('cb3b5462e6cc8781cc586853125aff8'))
    print('param     :', param_encrypt('hello'), '->', param_decrypt(param_encrypt('hello')))
    print('seal      :', unseal_param(seal_param({'a': 1})))
    print('bs_cookie :', bs_cookie('deadbeef12345678'))
