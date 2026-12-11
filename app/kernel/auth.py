# -*- coding: utf-8 -*-
"""
访问密码 / 登录会话
===================
本地单用户程序：默认账户 admin，首次打开软件必须先设置密码。

数据文件（都在 .imt 下）：
    auth.json      {"username": "admin", "salt": "...", "hash": "...", "initialized": true, "created_at": ...}
    sessions.json  {"<token>": {"username": "admin", "expires": 1234567890}}

忘记密码：删除 .imt/auth.json 后重启程序，会重新进入「首次设置密码」。
"""
import hashlib
import json
import os
import secrets
import threading
import time

from . import account_store as store

AUTH_FILE = os.path.join(store.DATA_DIR, 'auth.json')
SESS_FILE = os.path.join(store.DATA_DIR, 'sessions.json')
COOKIE_NAME = 'imt_session'
SESSION_TTL = 30 * 24 * 3600      # 30 天
DEFAULT_USER = 'admin'
MIN_PWD_LEN = 6
_LOCK = threading.RLock()


def _read(path, default):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default


def _write(path, obj):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except Exception:
        pass


def _hash(password, salt):
    return hashlib.sha256((salt + '::' + password).encode('utf-8')).hexdigest()


# ---------------------------------------------------------------- 密码

def load_auth():
    a = _read(AUTH_FILE, None)
    return a if isinstance(a, dict) else {}


def is_initialized():
    a = load_auth()
    return bool(a.get('initialized') and a.get('hash'))


def get_username():
    a = load_auth()
    return str(a.get('username') or DEFAULT_USER)


def setup_password(password):
    """首次设置密码。返回 (ok, message)。"""
    pwd = str(password or '')
    if len(pwd) < MIN_PWD_LEN:
        return False, '密码至少 %d 位' % MIN_PWD_LEN
    with _LOCK:
        if is_initialized():
            return False, '密码已设置过，请直接登录'
        salt = secrets.token_hex(16)
        _write(AUTH_FILE, {
            'username': DEFAULT_USER,
            'salt': salt,
            'hash': _hash(pwd, salt),
            'initialized': True,
            'created_at': int(time.time()),
            'updated_at': int(time.time()),
        })
    return True, '密码设置成功'


def verify_password(password):
    a = load_auth()
    if not a.get('hash'):
        return False
    return secrets.compare_digest(_hash(str(password or ''), str(a.get('salt') or '')),
                                  str(a.get('hash') or ''))


def change_password(old_password, new_password):
    with _LOCK:
        if not is_initialized():
            return False, '尚未设置密码'
        if not verify_password(old_password):
            return False, '原密码不正确'
        pwd = str(new_password or '')
        if len(pwd) < MIN_PWD_LEN:
            return False, '新密码至少 %d 位' % MIN_PWD_LEN
        if pwd == str(old_password or ''):
            return False, '新密码不能与原密码相同'
        a = load_auth()
        salt = secrets.token_hex(16)
        a['salt'] = salt
        a['hash'] = _hash(pwd, salt)
        a['updated_at'] = int(time.time())
        _write(AUTH_FILE, a)
    # 改密后清掉所有会话，要求重新登录
    clear_sessions()
    return True, '密码已修改，请用新密码登录'


# ---------------------------------------------------------------- 会话

def _load_sessions():
    s = _read(SESS_FILE, {})
    if not isinstance(s, dict):
        return {}
    now = time.time()
    return {k: v for k, v in s.items()
            if isinstance(v, dict) and float(v.get('expires') or 0) > now}


def create_session(username=None):
    with _LOCK:
        sess = _load_sessions()
        token = secrets.token_urlsafe(32)
        sess[token] = {'username': username or get_username(),
                       'expires': time.time() + SESSION_TTL,
                       'created': time.time()}
        _write(SESS_FILE, sess)
    return token


def check_session(token):
    if not token:
        return False
    with _LOCK:
        sess = _load_sessions()
    return token in sess


def revoke_session(token):
    if not token:
        return
    with _LOCK:
        sess = _load_sessions()
        if token in sess:
            sess.pop(token, None)
            _write(SESS_FILE, sess)


def clear_sessions():
    _write(SESS_FILE, {})


def reset_all():
    """彻底重置（忘记密码兜底用）。"""
    try:
        os.remove(AUTH_FILE)
    except Exception:
        pass
    clear_sessions()


# ---------------------------------------------------------------- HTTP 辅助

def token_from_headers(headers):
    """从请求头 Cookie 里取会话 token。"""
    try:
        raw = headers.get('Cookie') or headers.get('cookie') or ''
    except Exception:
        raw = ''
    for part in str(raw).split(';'):
        part = part.strip()
        if part.startswith(COOKIE_NAME + '='):
            return part[len(COOKIE_NAME) + 1:]
    return ''


def session_cookie(token, max_age=SESSION_TTL):
    return '%s=%s; Path=/; Max-Age=%d; SameSite=Lax; HttpOnly' % (
        COOKIE_NAME, token, int(max_age))


def clear_cookie():
    return '%s=; Path=/; Max-Age=0; SameSite=Lax; HttpOnly' % COOKIE_NAME
