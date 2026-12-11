# -*- coding: utf-8 -*-
"""
代理池（纯 Python）：提取 API / 手动代理 / TCP 预检 / 出口 IP 查询
===============================================================
配置格式：
    proxy_config.json: {"mode": "api"|"manual"|"direct", "apiUrl": "...", "strategy": "rotate", "manualProxies": [...]}
    proxies.json:      代理节点清单（提取后缓存）
"""
import socket
import threading
import time
import urllib.request
import urllib.error

from . import account_store as store

_LOCK = threading.RLock()
_POOL_CACHE = {'list': [], 'ts': 0}
_TTL = 60


def _extract_one(api_url):
    with urllib.request.urlopen(api_url, timeout=15) as r:
        raw = r.read().decode('utf-8', 'ignore').strip()
    if not raw:
        return ''
    raw = raw.replace('\r', '\n').split('\n')[0].strip()
    if not raw:
        return ''
    if raw.startswith('http'):
        return raw
    if ':' not in raw:
        raw += ':80'
    return 'http://' + raw


def tcp_check(proxy, timeout=1.5):
    """TCP 预检：解析 host:port 并尝试连接"""
    p = proxy.replace('http://', '').replace('https://', '')
    if '@' in p:
        p = p.rsplit('@', 1)[1]
    host, _, port = p.partition(':')
    try:
        with socket.create_connection((host, int(port or 80)), timeout=timeout):
            return True
    except Exception:
        return False


def fetch_pool(config=None):
    cfg = config if config is not None else store.load_proxy_config()
    mode = cfg.get('mode', 'direct')
    if mode == 'api':
        url = cfg.get('apiUrl', '')
        if not url:
            return {'ok': False, 'message': '提取链接为空'}
        try:
            px = _extract_one(url)
        except Exception as e:
            return {'ok': False, 'message': '提取失败: %s' % e}
        if not tcp_check(px):
            return {'ok': False, 'message': '提取到的代理不可达: %s' % px}
        with _LOCK:
            _POOL_CACHE['list'] = [px] + [x for x in _POOL_CACHE['list'] if x != px]
            _POOL_CACHE['ts'] = time.time()
        return {'ok': True, 'proxy': px}
    if mode == 'manual':
        mps = cfg.get('manualProxies') or []
        alive = [p for p in mps if tcp_check(p)]
        if not alive:
            return {'ok': False, 'message': '手动代理全部不可达'}
        with _LOCK:
            _POOL_CACHE['list'] = alive
            _POOL_CACHE['ts'] = time.time()
        return {'ok': True, 'proxy': alive[0]}
    return {'ok': False, 'message': '当前为直连模式（无代理池）'}


def get_proxy(refresh=False):
    """拿一个可用代理（缓存 TTL 内直接复用）"""
    with _LOCK:
        if (not refresh and _POOL_CACHE['list']
                and time.time() - _POOL_CACHE['ts'] < _TTL):
            return _POOL_CACHE['list'][0]
    r = fetch_pool()
    return r.get('proxy', '') if r.get('ok') else ''


def egress_ip(proxy=''):
    """查询出口 IP：http://ip-api.com/json（带代理或直连）"""
    url = 'http://ip-api.com/json?fields=query'
    try:
        handler = urllib.request.ProxyHandler(
            {'http': proxy, 'https': proxy}) if proxy else None
        opener = urllib.request.build_opener(handler) if handler else urllib.request.build_opener()
        with opener.open(url, timeout=12) as r:
            import json
            d = json.loads(r.read().decode('utf-8', 'ignore'))
            return d.get('query') or ''
    except Exception:
        return ''
