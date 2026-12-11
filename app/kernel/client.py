# -*- coding: utf-8 -*-
"""
纯 Python 版 local 模式客户端（真·i茅台 APP 接口）
==================================================
不需要任何编译依赖，只依赖标准库；如果环境里有 `curl_cffi` 就顺便用上它
（TLS 指纹更像真机，风控更友好）。

    from imt_local import IMTLocal
    cli = IMTLocal()
    print(cli.send_code('13800000000'))            # {'code': 2000}
    r = cli.login('13800000000', '123456')         # 验证码正确时返回 token/cookie
    if r['ok']:
        print(r['token'])

协议定义见 `protocol.py` 顶部注释。
"""
import json
import os
import random
import time

from . import protocol as P
from .device import DeviceProfile, from_account_record, random_device

try:                       # 有就用，没有就退回标准库
    from curl_cffi import requests as _cffi
except Exception:          # pragma: no cover
    _cffi = None

try:
    import requests as _requests
except Exception:          # pragma: no cover
    _requests = None


def _setup_ca():
    """把 CA 证书指到纯英文路径：libcurl 读不了含中文的路径（中文安装目录必踩）"""
    for env in ('SSL_CERT_FILE', 'REQUESTS_CA_BUNDLE', 'CURL_CA_BUNDLE'):
        if os.environ.get(env) and os.path.isfile(os.environ[env]):
            return os.environ[env]
    here = os.path.dirname(os.path.abspath(__file__))
    for cand in (r'C:\ProgramData\IMT\cacert.pem',
                 os.path.join(here, 'certifi', 'cacert.pem'),
                 os.path.join(here, 'cacert.pem')):
        if not os.path.isfile(cand):
            continue
        if all(ord(c) < 128 for c in cand):
            for env in ('SSL_CERT_FILE', 'REQUESTS_CA_BUNDLE', 'CURL_CA_BUNDLE'):
                os.environ[env] = cand
            return cand
        # 证书在中文路径下：复制一份到纯英文目录再用
        try:
            dst_dir = os.path.join(os.environ.get('ProgramData', r'C:\ProgramData'), 'IMT')
            os.makedirs(dst_dir, exist_ok=True)
            dst = os.path.join(dst_dir, 'cacert.pem')
            if not os.path.isfile(dst) or os.path.getsize(dst) != os.path.getsize(cand):
                import shutil
                shutil.copyfile(cand, dst)
            for env in ('SSL_CERT_FILE', 'REQUESTS_CA_BUNDLE', 'CURL_CA_BUNDLE'):
                os.environ[env] = dst
            return dst
        except Exception:
            continue
    return ''


class IMTLocal(object):
    """i茅台 APP 域（local 模式）客户端"""

    def __init__(self, device=None, proxy=None, impersonate='chrome120',
                 timeout=15, signer=None, app_version=P.APP_VERSION):
        """
        :param device: device.DeviceProfile；不给就随机造一个（同一账号要长期固定同一个）
        :param proxy: 形如 'http://user:pass@host:port' 的代理（可选）
        :param impersonate: curl_cffi 的浏览器指纹（默认 chrome120）
        :param signer: 可选签名器 fn(device) -> {'MT-K':..., 'MT-V':...}
                       纯 Python 模式默认不签名（实测平台仍接受）；需要完全对齐 APP 时，
                       可传自定义签名器。
        """
        self.device = device or random_device()
        self.proxy = proxy or ''
        self.impersonate = impersonate
        self.timeout = timeout
        self.signer = signer
        self.app_version = app_version
        self.token = ''
        self.cookie = ''
        self.uid = ''
        self.mt_device_id = ''      # 登录后 i茅台 下发的设备 ID（account 记录里的 mt_device_id）
        self._ca = _setup_ca()
        self._session = None
        self.last_request = None

    # ------------------------------------------------------------------ #
    # 请求头
    # ------------------------------------------------------------------ #
    def build_headers(self, token='', signed=False, extra=None, with_device_token=True):
        d = self.device
        # MT-Device-ID：优先平台下发的 mt_device_id；否则本地按 raw_id 计算
        # （clips_ 链式 xor，与签名模块 make_device_token 完全一致）
        dev_id = self.mt_device_id or ''
        rid = getattr(d, 'raw_id', '')
        if not dev_id and rid:
            try:
                from .signer import device_token as _dt
                dev_id = _dt(rid)
            except Exception:
                pass
        h = {
            'MT-Token': token or '',
            'MT-Device-ID': dev_id,
            # 平台 2026-12 起要求 UA 带 moutaiapp 标识（短UA会 482/4820 版本拦截）
            'User-Agent': (getattr(d, 'webview_ua', '') or d.simple_ua),
            'MT-APP-Version': self.app_version,
            'MT-Request-ID': self._request_id(),
            'MT-Network-Type': 'WIFI',
            'MT-Bundle-ID': P.BUNDLE_ID,
            'MT-USER-TAG': '0',
            'MT-DTIME': P.now_dtime(),
            'MT-RS': d.screen,
            'MT-DOUBLE': '0',
            'MT-SIM': '0',
            'MT-ACBE': '0',
            'MT-ACB': '0',
            'MT-ACBM': '0',
            'Content-Type': 'application/json; charset=UTF-8',
        }
        if with_device_token:
            # 这两个是固定的设备指纹串，带上更接近真机
            h['MT-R'] = P.MT_R_DEFAULT
            h['MT-SN'] = P.MT_SN_DEFAULT
        if getattr(d, 'bs_dvid', ''):
            # BS-DVID：设备验证标识。签名模块的 build_app_base_hdr 在有值时才会带上这个头；
            # 只有从老账号记录恢复设备时才有值（新随机设备为空 → 不带，平台也接受）
            h['BS-DVID'] = d.bs_dvid
        if signed and self.signer:
            try:
                h.update(self.signer(d) or {})
            except Exception:
                pass
        if extra:
            h.update(extra)
        return h

    @staticmethod
    def _request_id():
        return '%08x-%04x-%04x-%04x-%012x' % (
            int(time.time()) & 0xffffffff,
            random.getrandbits(16), random.getrandbits(16), random.getrandbits(16),
            random.getrandbits(48))

    # ------------------------------------------------------------------ #
    # 传输层
    # ------------------------------------------------------------------ #
    def _session_obj(self):
        if self._session is not None:
            return self._session
        if _cffi is not None:
            try:
                self._session = _cffi.Session(impersonate=self.impersonate)
                return self._session
            except Exception:
                self._session = None
        if _requests is not None:
            self._session = _requests.Session()
        return self._session

    def request(self, method, path, body=None, params=None, token='', signed=False,
                headers=None, full_url=None):
        """发一个 APP 域请求，返回 (status_code, json_dict_or_text)"""
        url = full_url or (P.API_HOST + path)
        h = self.build_headers(token=token, signed=signed, extra=headers)
        proxies = {'http': self.proxy, 'https': self.proxy} if self.proxy else None
        sess = self._session_obj()
        if sess is None:      # 最后兜底：标准库
            return self._urllib(method, url, body, params, h)
        kwargs = {'headers': h, 'timeout': self.timeout}
        if body is not None:
            kwargs['json'] = body
        if params:
            kwargs['params'] = params
        if proxies:
            try:
                kwargs['proxies'] = proxies
            except Exception:
                pass
        t0 = time.time()
        try:
            r = sess.request(method, url, **kwargs)
            status = getattr(r, 'status_code', 0)
            try:
                data = r.json()
            except Exception:
                data = {'raw': getattr(r, 'text', '')[:1000]}
            self.last_request = {'method': method, 'url': url, 'headers': h,
                                 'body': body, 'status': status, 'resp': data,
                                 'ms': int((time.time() - t0) * 1000)}
            return status, data
        except Exception as e:
            self.last_request = {'method': method, 'url': url, 'headers': h,
                                 'body': body, 'error': '%s: %s' % (type(e).__name__, e),
                                 'ms': int((time.time() - t0) * 1000)}
            return 0, {'error': str(e)}

    def _urllib(self, method, url, body, params, headers):
        import urllib.parse
        import urllib.request
        if params:
            url += ('&' if '?' in url else '?') + urllib.parse.urlencode(params)
        data = json.dumps(body, ensure_ascii=False).encode('utf-8') if body is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                raw = r.read().decode('utf-8', 'ignore')
                status = r.status
        except Exception as e:
            return 0, {'error': str(e)}
        try:
            return status, json.loads(raw)
        except Exception:
            return status, {'raw': raw[:1000]}

    # ------------------------------------------------------------------ #
    # 业务方法
    # ------------------------------------------------------------------ #
    def send_code(self, mobile):
        """发送登录验证码 → 通常返回 {'code': 2000}"""
        body = P.send_code_body(str(mobile))
        return self.request('POST', P.SEND_CODE_PATH, body=body)[1]

    def login(self, mobile, vcode):
        """登录：验证码正确时返回 token/cookie（已归一化）。

        返回：{'ok', 'code', 'message', 'token', 'cookie', 'raw'}
        """
        body = P.login_body(str(mobile), str(vcode))
        _, resp = self.request('POST', P.LOGIN_PATH, body=body, signed=True)
        return P.normalize_login(resp)

    def user_info(self, token):
        """用 Token 拉用户信息（验证 Token 是否有效 / 设备是否匹配）"""
        return self.request('GET', P.USER_INFO_PATH, token=token)[1]

    def app_get(self, path, params=None, token=''):
        return self.request('GET', path, params=params, token=token)[1]

    def app_post(self, path, body=None, token='', signed=False):
        return self.request('POST', path, body=body or {}, token=token, signed=signed)[1]

    # ------------------------------------------------------------------ #
    # 与 imt accounts.json 记录互转
    # ------------------------------------------------------------------ #
    def device_record(self):
        return self.device.to_dict()

    @classmethod
    def from_account(cls, rec, proxy=None, signer=None):
        """用 imt accounts.json 里的一条账号记录恢复客户端（设备指纹与登录时一致）

        会把记录里的 bs_dvid / mt_device_id / token / cookie / user_id 一起带过来——
        这几个是 i茅台 判断"设备是否一致"的关键，缺 bs_dvid 旧 Token 会直接 401。
        """
        cli = cls(device=from_account_record(rec), proxy=proxy, signer=signer)
        cli.token = rec.get('token') or ''
        cli.cookie = rec.get('cookie') or ''
        cli.uid = str(rec.get('user_id') or rec.get('uid') or '')
        dh = rec.get('deviceHeaders') if isinstance(rec.get('deviceHeaders'), dict) else {}
        cli.mt_device_id = rec.get('mt_device_id') or dh.get('mtDeviceId') or ''
        return cli


if __name__ == '__main__':
    cli = IMTLocal()
    print('device:', cli.device)
    print('headers:', json.dumps(cli.build_headers(), ensure_ascii=False, indent=1))
    print('vcode body:', P.send_code_body('13800138000'))
