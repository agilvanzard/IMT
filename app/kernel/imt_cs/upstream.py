# -*- coding: utf-8 -*-
"""
上游访问层
==========
两种后端：

1. ``PlainUpstream``（默认，零依赖）
   直接用 urllib 抓 i茅台 客服页面/静态资源。页面类请求不需要登录态，
   接口类请求会带上 Cookie（MT-Token-Wap / MT-Device-ID-Wap）与 BS-DVID 头。

2. ``EngineUpstream``（可选，需外部签名模块目录）
   接口类请求（/mt-customer/* 等）用外部签名模块的 ``Session.h5_simple_get/post``
   发，自动带 H5 签名头与 gdxidpyhxdE Cookie —— 与平台完全一致，成功率最高。
   找不到内核目录时自动退回 PlainUpstream。
"""
import json
import os
import sys
import urllib.parse
import urllib.request


class Response(object):
    def __init__(self, status=0, headers=None, content=b'', error=''):
        self.status = status
        self.headers = headers or {}
        self.content = content
        self.error = error

    @property
    def text(self):
        return self.content.decode('utf-8', 'ignore') if isinstance(self.content, bytes) else str(self.content)

    def json(self):
        try:
            return json.loads(self.text)
        except Exception:
            return {}


def _decompress(raw, headers):
    enc = (headers.get('Content-Encoding') or headers.get('content-encoding') or '').lower()
    if 'gzip' in enc:
        import gzip
        try:
            return gzip.decompress(raw)
        except Exception:
            return raw
    return raw


class PlainUpstream(object):
    """urllib 直连上游"""

    def __init__(self, timeout=30, log=print):
        self.timeout = timeout
        self._log = log
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def request(self, method, url, headers=None, body=None, timeout=None):
        h = {'Accept-Language': 'zh-CN,zh;q=0.9',
             'Accept-Encoding': 'gzip',
             'Connection': 'keep-alive'}
        h.update(headers or {})
        data = body if isinstance(body, (bytes, type(None))) else str(body).encode('utf-8')
        req = urllib.request.Request(url, data=data, headers=h, method=method.upper())
        try:
            with self._opener.open(req, timeout=timeout or self.timeout) as r:
                raw = r.read()
                hd = {k: v for k, v in r.headers.items()}
                return Response(r.status, hd, _decompress(raw, hd))
        except Exception as e:
            self._log('[upstream] %s %s 失败: %s' % (method, url[:120], e))
            return Response(502, {}, b'', str(e))


class EngineUpstream(PlainUpstream):
    """借外部签名模块发 H5 签名请求（接口类请求用）"""

    DEFAULT_APP = [
        os.environ.get('IMT_APP', ''),
    ]

    def __init__(self, app_dir=None, timeout=30, log=print):
        PlainUpstream.__init__(self, timeout=timeout, log=log)
        self.app_dir = app_dir or self._find_app()
        self._session_mod = None
        self._sessions = {}
        self._load_error = ''

    @classmethod
    def find_app(cls):
        for cand in cls.DEFAULT_APP:
            if cand and os.path.isfile(os.path.join(cand, 'core', 'imt_sign.cp310-win_amd64.pyd')):
                return cand
        return ''

    @staticmethod
    def _find_app():
        return EngineUpstream.find_app()

    def available(self):
        return bool(self.app_dir) and os.path.isdir(self.app_dir)

    def load(self):
        if self._session_mod is not None or self._load_error:
            return self._session_mod
        if not self.available():
            self._load_error = '找不到 imt app 目录'
            return None
        ca = r'C:\ProgramData\IMT\cacert.pem'
        if os.path.isfile(ca):
            for env in ('SSL_CERT_FILE', 'REQUESTS_CA_BUNDLE', 'CURL_CA_BUNDLE'):
                os.environ[env] = ca
        try:
            if self.app_dir not in sys.path:
                sys.path.insert(0, self.app_dir)
            import certifi
            if os.environ.get('SSL_CERT_FILE'):
                certifi.where = lambda: os.environ['SSL_CERT_FILE']
        except Exception:
            pass
        try:
            import core.session as cs
            self._session_mod = cs
            return cs
        except Exception as e:
            self._load_error = '%s: %s' % (type(e).__name__, e)
            self._log('[engine] 加载核心失败:', e)
            return None

    def session(self, record):
        cs = self.load()
        if cs is None:
            return None
        mobile = str((record or {}).get('mobile') or '')
        if mobile in self._sessions:
            return self._sessions[mobile]
        try:
            rec = dict(record)
            sess = cs.MtSession.from_record(rec)
            # 老记录是扁平格式：补回 bs_dvid / ua / 屏幕等，设备一致性更稳
            try:
                dev = sess.device
                for attr, key in (('bs_dvid', 'bs_dvid'), ('simple_ua', 'ua'), ('screen', 'mt_rs'),
                                  ('raw_id', 'device_id_raw'), ('aid', 'did')):
                    v = rec.get(key)
                    if v and not getattr(dev, attr, ''):
                        setattr(dev, attr, v)
            except Exception:
                pass
            self._sessions[mobile] = sess
            return sess
        except Exception as e:
            self._log('[engine] 建会话失败:', e)
            return None

    def signed_get(self, code, record, url):
        sess = self.session(record)
        if sess is None:
            return None
        try:
            r = sess.h5_simple_get('', full_url=url)
            return Response(r.status_code, dict(r.headers), r.content)
        except Exception as e:
            self._log('[engine] signed GET 失败:', e)
            return None

    def signed_post(self, code, record, url, body):
        sess = self.session(record)
        if sess is None:
            return None
        try:
            r = sess.h5_simple_post('', body=body or {}, full_url=url)
            return Response(r.status_code, dict(r.headers), r.content)
        except Exception as e:
            self._log('[engine] signed POST 失败:', e)
            return None
