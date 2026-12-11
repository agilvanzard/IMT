# -*- coding: utf-8 -*-
"""
在线客服反代核心
================
把 i茅台 官方在线客服 H5「搬」到本地一个路径下，并注入账号登录态：

    GET  /cs/im?mobile=138...   客服首页（改写 + 注入）
    GET  /cs/<...>              h5 域名下的页面/接口（接口需 H5 签名，走内核）
    GET  /cs-fe/<...>           fe 前端静态资源
    GET  /cs-res/<...>          resource 图片/字体/wasm
    POST /api/customer/apply    申请人工客服（i茅台 官方 API）

与平台 `Handler._proxy_customer_service` 一一对应；差别是这里做成了纯函数式
`handle(method, path, headers, body)`，方便挂在 Flask/FastAPI/自建服务里。
"""
import json
import urllib.parse

from . import config, rewrite
from .accounts import AccountStore
from .apply import apply_human
from .upstream import EngineUpstream, PlainUpstream

SKIP_REQ_HEADERS = {
    'host', 'connection', 'content-length', 'accept-encoding', 'cookie',
    'origin', 'referer', 'user-agent', 'x-mobile',
}


class CustomerServiceProxy(object):
    def __init__(self, accounts_path=None, app_dir=None, prefer_engine=True,
                 timeout=30, log=print):
        self.log = log
        self.accounts = AccountStore(accounts_path)
        self.plain = PlainUpstream(timeout=timeout, log=log)
        self.engine = EngineUpstream(app_dir=app_dir, timeout=timeout, log=log) \
            if prefer_engine else None

    # ------------------------------------------------------------------ #
    def handle(self, method, target, headers=None, body=b''):
        """返回 (status, resp_headers:dict, content:bytes)"""
        headers = headers or {}
        method = (method or 'GET').upper()
        parsed = urllib.parse.urlsplit(target)
        path = parsed.path or '/'

        if path == '/health':
            return self._json(200, {'ok': True, 'engine': bool(self.engine and self.engine.available()),
                                    'accounts': self.accounts.mobiles()[:5]})
        if path == '/api/customer/apply':
            if method != 'POST':
                return self._json(405, {'ok': False, 'message': '请用 POST'})
            try:
                payload = json.loads(body.decode('utf-8')) if body else {}
            except Exception:
                payload = {}
            mobile = str(payload.get('mobile') or '').strip()
            return self._json(200, apply_human(self, mobile))

        # 1) 路由到上游
        up_url, is_api = config.route(path)
        mobile = ''
        q = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
        if q.get('mobile'):
            mobile = q['mobile'][0]
        if not mobile:
            mobile = str(headers.get('X-Mobile') or headers.get('x-mobile') or '')
        # 转发时去掉 mobile 参数（那是本地用的）
        fwd_q = [(k, v) for k, vs in q.items() if k != 'mobile' for v in vs]
        if fwd_q:
            up_url += '?' + urllib.parse.urlencode(fwd_q)

        account = self.accounts.find(mobile) if mobile else None

        # 2) 组装上游请求头
        up_headers = {'User-Agent': config.UA, 'Referer': config.REFERER}
        for k, v in headers.items():
            lk = str(k).lower()
            if lk in SKIP_REQ_HEADERS or lk.startswith('sec-') or lk.startswith('accept'):
                continue
            up_headers[k] = v
        if account:
            if account.get('bs_dvid'):
                up_headers[config.HEADER_BS_DVID] = account['bs_dvid']
            cookies = []
            if account.get('token'):
                cookies.append('%s=%s' % (config.COOKIE_TOKEN, account['token']))
            if account.get('device_id_raw'):
                cookies.append('%s=%s' % (config.COOKIE_DEVICE, account['device_id_raw']))
            if cookies:
                up_headers['Cookie'] = '; '.join(cookies)

        # 3) 发请求：接口优先走内核签名，其余走普通直连
        resp = None
        if self.engine and self.engine.available() and account and is_api:
            if method == 'GET':
                resp = self.engine.signed_get(mobile, account['record'], up_url)
            else:
                try:
                    payload = json.loads(body.decode('utf-8')) if body else {}
                except Exception:
                    payload = {}
                resp = self.engine.signed_post(mobile, account['record'], up_url, payload)
        if resp is None:
            resp = self.plain.request(method, up_url, headers=up_headers, body=body)

        return self._finish(path, resp, account)

    # ------------------------------------------------------------------ #
    def _finish(self, path, resp, account):
        ctype = resp.headers.get('Content-Type') or resp.headers.get('content-type') \
            or 'application/octet-stream'
        content = resp.content or b''
        text = ''
        if rewrite.is_text(ctype):
            text = content.decode('utf-8', 'ignore')
            text = rewrite.rewrite_text(text)
            # 客服首页：注入 <base> + 工具脚本
            if 'html' in ctype and (path.rstrip('/') == '/cs/im' or path in ('/cs', '/cs/')):
                text = rewrite.inject(text, (account or {}).get('mobile') or '')
            content = text.encode('utf-8')

        out = {'Content-Type': ctype, 'Cache-Control': 'no-store'}
        if account and 'html' in ctype:
            def _cv(v):
                s = str(v or '').strip()
                # 清洗历史污染：['MT-xxx'] / ["MT-xxx"] / 引号
                for _ in range(3):
                    if s.startswith('[') and s.endswith(']'):
                        s = s[1:-1].strip()
                    if s[:1] in ('"', "'"):
                        s = s[1:]
                    if s[-1:] in ('"', "'"):
                        s = s[:-1]
                    s = s.strip()
                return s
            cookies = []
            if account.get('token'):
                cookies.append('%s=%s; Path=/; SameSite=Lax' % (
                    config.COOKIE_TOKEN, _cv(account['token'])))
            # device id 必须与 token 的 JWT deviceId 一致，否则上游 4011 device id inconsistency
            _did = ''
            try:
                from .. import session as _sess
                _did = _sess.jwt_claims(account.get('token') or '').get('deviceId') or ''
            except Exception:
                _did = ''
            if not _did:
                _did = account.get('device_id_raw') or ''
            if _did:
                cookies.append('%s=%s; Path=/; SameSite=Lax' % (
                    config.COOKIE_DEVICE, _cv(_did)))
            if cookies:
                out['Set-Cookie'] = cookies       # 列表：由 server 逐个写回
        return resp.status or 502, out, content

    @staticmethod
    def _json(status, obj):
        return status, {'Content-Type': 'application/json; charset=utf-8'}, \
            json.dumps(obj, ensure_ascii=False).encode('utf-8')
