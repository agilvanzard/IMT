# -*- coding: utf-8 -*-
"""
账号业务（纯 Python）：发码 / 登录 / 刷新 / 导入导出 / 分组
==========================================================
所有平台请求都走 kernel.client.IMTLocal（纯 Python，无编译依赖）。
"""
import json
import time
import uuid

from . import account_store as store
from . import protocol as P
from . import session as H5
from .client import IMTLocal
from .device import DeviceProfile, from_account_record, random_device
from .signer import pure_signer

# mobile -> 临时设备（发码后登录前暂存，保证发码与登录同设备）
_PENDING_DEVICES = {}


def _resolve_proxy(proxy):
    """把 '__pool__' 解析成真实代理 URL（拿不到就走直连），其余原样"""
    if proxy in ('__pool__', 'pool'):
        try:
            from . import proxy_pool
            return proxy_pool.get_proxy() or ''
        except Exception:
            return ''
    return proxy or ''


def _client_for_record(rec, proxy=''):
    """从账号记录构建客户端（设备指纹与登录时一致）"""
    cli = IMTLocal.from_account(rec, proxy=_resolve_proxy(proxy), signer=pure_signer)
    return cli


def send_code(mobile, proxy=''):
    """发码：随机新设备暂存，返回平台响应"""
    dev = random_device()
    _PENDING_DEVICES[str(mobile)] = dev
    cli = IMTLocal(device=dev, proxy=proxy, signer=pure_signer)
    resp = cli.send_code(str(mobile))
    return resp, dev


def login(mobile, vcode, proxy=''):
    """登录：用发码时的设备换取 token，成功后落库并返回记录"""
    dev = _PENDING_DEVICES.pop(str(mobile), None) or random_device()
    cli = IMTLocal(device=dev, proxy=proxy, signer=pure_signer)
    resp = cli.login(str(mobile), str(vcode))
    if not resp.get('ok'):
        return resp
    token = resp.get('token') or ''
    cookie = resp.get('cookie') or ''
    try:
        claims = H5.jwt_claims(token)
        uid = claims.get('userId') or ''
        dev_id = claims.get('deviceId') or ''
    except Exception:
        uid, dev_id = '', ''
    rec = build_record(str(mobile), dev, token, cookie, str(uid), dev_id)
    # 从登录响应的平台数据里直接取用户信息（新号也能立刻拿到真实实名状态）
    try:
        _raw = resp.get('raw') if isinstance(resp.get('raw'), dict) else {}
        _d = _raw.get('data') if isinstance(_raw.get('data'), dict) else {}
        if not _d and isinstance(_raw, dict):
            _d = _raw
        if isinstance(_d, dict):
            if _d.get('verifyStatus') is not None:
                try:
                    rec['verifyStatus'] = int(_d.get('verifyStatus') or 0)
                except Exception:
                    pass
            if _d.get('userName'):
                rec['userName'] = str(_d['userName'])
            _rt0 = _d.get('registerTime') or _d.get('register_date') or ''
            if _rt0:
                if isinstance(_rt0, (int, float)) and _rt0 > 1000000000000:
                    rec['registerTime'] = time.strftime('%Y-%m-%d', time.localtime(_rt0 / 1000))
                elif isinstance(_rt0, (int, float)) and _rt0 > 1000000000:
                    rec['registerTime'] = time.strftime('%Y-%m-%d', time.localtime(_rt0))
                else:
                    rec['registerTime'] = str(_rt0)[:10]
            if _d.get('idCode') and not rec.get('idCode'):
                rec['idCode'] = str(_d['idCode'])
    except Exception:
        pass
    # 自动绑定 H5 会话：用同一验证码尝试 H5 域登录（成功则订单等 H5 功能立即可用；
    # 平台若不允许同码复用则静默跳过，前端仍可走「绑定H5」入口）
    try:
        _st, h5r = H5.h5_login(str(mobile), str(vcode))
        if h5r.get('ok') and h5r.get('wap_token'):
            rec['wap_token'] = h5r['wap_token']
            rec['wap_device_id'] = h5r.get('wap_device_id') or ''
    except Exception:
        pass
    store.upsert_account(rec)
    # 登录后立即拉一次真实用户信息（昵称 / 实名状态 / 注册时间）
    try:
        refresh(str(mobile), proxy)
        _rec2 = store.find_account(str(mobile))
        if isinstance(_rec2, dict):
            rec = _rec2
    except Exception:
        pass
    resp['record'] = rec
    return resp


def build_record(mobile, dev, token, cookie, uid, dev_id):
    """构造账号记录（设备字段全链路一致）"""
    now = int(time.time() * 1000)
    import hashlib
    return {
        'mobile': mobile,
        'userId': int(uid) if str(uid).isdigit() else 0,
        'userName': mobile,
        'verifyStatus': None,   # 未知，登录响应/refresh 会填真实值
        'token': token,
        'cookie': cookie,
        'mt_device_id': dev_id,
        'device_id_raw': dev.raw_id,
        'did': dev.raw_id[:16] if dev.raw_id else '',
        'ua': dev.simple_ua,
        'mt_rs': dev.screen,
        'bs_dvid': dev.bs_dvid or '',
        'deviceHeaders': {
            'mtDeviceId': dev_id,
            'bsDvid': dev.bs_dvid or '',
            'mtR': P.MT_R_DEFAULT,
            'mtSn': P.MT_SN_DEFAULT,
            'userAgent': dev.webview_ua,
            'simpleUserAgent': dev.simple_ua,
            'deviceIdPlain': dev.raw_id or '',
            'deviceInfo': hashlib.md5((dev.raw_id or uuid.uuid4().hex).encode()).hexdigest()[:32],
            'mtInfo': uuid.uuid4().hex,
            'mtDtime': P.now_dtime(),
            'mtRs': dev.screen,
        },
        'device_profile_json': json.dumps(dev.to_dict(), ensure_ascii=False),
        'lastLoginTime': now,
        'registerTime': '',   # 真实注册时间由 refresh 从平台补齐
        'kicked': False,
        'cancelled': False,
        'proxyUrl': '',
    }


def refresh(mobile, proxy=''):
    """user_info 刷新账号状态（tokenAlive/verifyStatus/kicked）"""
    rec = store.find_account(mobile)
    if not rec:
        return {'ok': False, 'message': '账号不存在'}
    cli = _client_for_record(rec, proxy or rec.get('proxyUrl') or '')
    resp = cli.user_info(rec.get('token') or '')
    code = resp.get('code') if isinstance(resp, dict) else None
    rec['lastCheck'] = int(time.time() * 1000)
    rec['verifyStatus'] = (resp.get('data') or {}).get('verifyStatus', rec.get('verifyStatus', 0)) \
        if isinstance(resp.get('data'), dict) else rec.get('verifyStatus', 0)
    rec['tokenAlive'] = (code == 2000 or code == '2000')
    rec['kicked'] = code in (4013, '4013') or '已在其他设备登录' in str(resp.get('message') or '')
    _rd = resp.get('data') if isinstance(resp.get('data'), dict) else {}
    rec['userName'] = _rd.get('userName', rec.get('userName')) or rec.get('userName')
    # 注册时间（平台字段，可能为字符串日期或毫秒时间戳）
    try:
        _rt = _rd.get('registerTime') or _rd.get('register_date') or ''
        if isinstance(_rt, (int, float)) and _rt > 1000000000000:
            rec['registerTime'] = time.strftime('%Y-%m-%d', time.localtime(_rt / 1000))
        elif isinstance(_rt, (int, float)) and _rt > 1000000000:
            rec['registerTime'] = time.strftime('%Y-%m-%d', time.localtime(_rt))
        elif _rt:
            rec['registerTime'] = str(_rt)[:10]
    except Exception:
        pass
    store.upsert_account(rec)
    return {'ok': True, 'code': code, 'resp': resp, 'record': rec}


def logout(mobile):
    """注销：平台 cancel + 本地删除"""
    rec = store.find_account(mobile)
    if not rec:
        return {'ok': False, 'message': '账号不存在'}
    try:
        cli = _client_for_record(rec)
        cli.app_post('/xhr/front/user/register/cancel', token=rec.get('token') or '')
    except Exception:
        pass
    store.delete_account(mobile)
    return {'ok': True, 'message': '已注销'}


def list_accounts():
    """账号列表（原记录 + 前端衍生字段）"""
    out = []
    for rec in store.load_accounts():
        r = dict(rec)
        if 'tokenAlive' not in r:
            r['tokenAlive'] = True
        out.append(r)
    return out


# ------------------------------------------------------------------ #
# 导入 / 导出
# ------------------------------------------------------------------ #
def import_json_text(text):
    """导入：支持 JSON 数组 / {'accounts': [...]} / 单账号对象"""
    try:
        data = json.loads(text)
    except Exception:
        return {'ok': False, 'message': 'JSON 解析失败'}
    if isinstance(data, dict) and isinstance(data.get('accounts'), list):
        rows = data['accounts']
    elif isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        rows = [data]
    else:
        return {'ok': False, 'message': '格式不支持'}
    ok = 0
    for r in rows:
        if isinstance(r, dict) and r.get('mobile'):
            store.upsert_account(r)
            ok += 1
    return {'ok': True, 'imported': ok}


def export_json():
    rows = store.load_accounts()
    return json.dumps({'exportedAt': time.strftime('%Y-%m-%d %H:%M:%S'),
                       'count': len(rows), 'accounts': rows}, ensure_ascii=False)
