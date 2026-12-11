# -*- coding: utf-8 -*-
"""
账号存取（纯 Python）
====================
数据目录：程序根目录/.imt/accounts.json（便携式，与其它软件隔离）
记录格式说明（mobile/userId/token/cookie/deviceHeaders/device_id_raw/...）
"""
import json
import os
import threading

APP_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.join(APP_ROOT, '.imt')
ACCOUNTS_FILE = os.path.join(DATA_DIR, 'accounts.json')
GROUPS_FILE = os.path.join(DATA_DIR, 'groups.json')
PROXY_CONFIG_FILE = os.path.join(DATA_DIR, 'proxy_config.json')
PROXIES_FILE = os.path.join(DATA_DIR, 'proxies.json')
DELETED_FILE = os.path.join(DATA_DIR, 'deleted_accounts.json')

_LOCK = threading.RLock()


def ensure_dir():
    os.makedirs(DATA_DIR, exist_ok=True)


def _read_json(path, default):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default


def _write_json(path, obj):
    ensure_dir()
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    try:
        os.replace(tmp, path)
    except OSError:
        os.remove(path)
        os.rename(tmp, path)


def load_accounts():
    with _LOCK:
        data = _read_json(ACCOUNTS_FILE, [])
    return data if isinstance(data, list) else []


def save_accounts(rows):
    with _LOCK:
        _write_json(ACCOUNTS_FILE, rows or [])


def find_account(mobile):
    mobile = str(mobile)
    for a in load_accounts():
        if str(a.get('mobile')) == mobile:
            return a
    return None


def upsert_account(rec):
    mobile = str(rec.get('mobile'))
    with _LOCK:
        rows = load_accounts()
        for i, a in enumerate(rows):
            if str(a.get('mobile')) == mobile:
                rows[i] = rec
                break
        else:
            rows.append(rec)
        _write_json(ACCOUNTS_FILE, rows)


def delete_account(mobile):
    mobile = str(mobile)
    with _LOCK:
        rows = [a for a in load_accounts() if str(a.get('mobile')) != mobile]
        _write_json(ACCOUNTS_FILE, rows)


def load_groups():
    data = _read_json(GROUPS_FILE, {})
    return data if isinstance(data, dict) else {}


def save_groups(g):
    _write_json(GROUPS_FILE, g)


def load_proxy_config():
    return _read_json(PROXY_CONFIG_FILE, {})


def save_proxy_config(c):
    _write_json(PROXY_CONFIG_FILE, c)


def load_proxies():
    data = _read_json(PROXIES_FILE, [])
    return data if isinstance(data, list) else []

# ---------------- 回收站（删除的账号可恢复） ----------------
def load_deleted():
    return _read_json(DELETED_FILE, [])


def save_deleted(rows):
    _write_json(DELETED_FILE, rows)


def move_to_deleted(mobile):
    """把账号从列表移除并放入回收站。返回 True=成功。"""
    import time as _t
    with _LOCK:
        rec = find_account(mobile)
        if not rec:
            return False
        rows = load_deleted()
        rows = [r for r in rows if str(r.get('mobile')) != str(mobile)]
        rows.insert(0, {'mobile': str(mobile), 'record': rec,
                        'deletedAt': int(_t.time())})
        save_deleted(rows)
        accs = [a for a in load_accounts() if str(a.get('mobile')) != str(mobile)]
        save_accounts(accs)
        return True


def restore_deleted(mobile):
    """从回收站恢复一个账号。"""
    with _LOCK:
        rows = load_deleted()
        hit = [r for r in rows if str(r.get('mobile')) == str(mobile)]
        if not hit:
            return False
        rec = hit[0].get('record') or {'mobile': str(mobile)}
        rows = [r for r in rows if str(r.get('mobile')) != str(mobile)]
        save_deleted(rows)
        upsert_account(rec)
        return True


def purge_deleted(mobile=None):
    """彻底删除回收站记录（不传 mobile 清空全部）。"""
    with _LOCK:
        if not mobile:
            save_deleted([])
            return True
        rows = [r for r in load_deleted() if str(r.get('mobile')) != str(mobile)]
        save_deleted(rows)
        return True
