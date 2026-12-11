# -*- coding: utf-8 -*-
"""
申请人工客服（i茅台 官方接口）
==============================
平台 `POST /api/customer/apply` 的真实实现（从 签名模块 整理 + 常量解码得到）：

    1) GET  https://h5.moutai519.com.cn/mt-customer/api/user/service/status
       -> data.imUserId
    2) POST https://h5.moutai519.com.cn/mt-customer/api/user/applyStaff
       body {"imUserId": ..., "staffId": "", "diversionInfo": ""}
       -> {"code":2000,"data":{"queueInfo":{"notifyMessage":"..."}}}

接口要求账号的 H5 登录态（MT-Token-Wap / MT-Device-ID-Wap / BS-DVID），
有外部签名模块时走签名请求，没有就退回普通请求（可能被风控拒绝）。
"""
import json

from . import config


def _cookie_header(account):
    parts = []
    if account.get('token'):
        parts.append('%s=%s' % (config.COOKIE_TOKEN, account['token']))
    if account.get('device_id_raw'):
        parts.append('%s=%s' % (config.COOKIE_DEVICE, account['device_id_raw']))
    return '; '.join(parts)


def _base_headers(account):
    h = {'User-Agent': config.UA, 'Referer': config.REFERER}
    if account.get('bs_dvid'):
        h[config.HEADER_BS_DVID] = account['bs_dvid']
    ck = _cookie_header(account)
    if ck:
        h['Cookie'] = ck
    return h


def apply_human(proxy, mobile):
    """给某个手机号申请人工客服；返回 {'ok', 'message', 'code', 'data'}"""
    mobile = str(mobile or '').strip()
    if not mobile:
        return {'ok': False, 'message': '缺少手机号'}
    account = proxy.accounts.find(mobile)
    if not account:
        return {'ok': False, 'message': '账号不存在: %s' % mobile}
    rec = account['record']
    use_engine = bool(proxy.engine and proxy.engine.available())

    try:
        # 1) 查 im 会话，拿 imUserId
        resp = None
        if use_engine:
            resp = proxy.engine.signed_get(mobile, rec, config.STATUS_URL)
        if resp is None:
            resp = proxy.plain.request('GET', config.STATUS_URL, headers=_base_headers(account))
        status_json = resp.json() or {}
        data = status_json.get('data') or {}
        im_uid = data.get('imUserId') or data.get('userId') or account.get('user_id') or ''

        # 2) 申请人工客服
        body = {'imUserId': im_uid, 'staffId': '', 'diversionInfo': ''}
        resp2 = None
        if use_engine:
            resp2 = proxy.engine.signed_post(mobile, rec, config.APPLY_URL, body)
        if resp2 is None:
            h = _base_headers(account)
            h['Content-Type'] = 'application/json'
            resp2 = proxy.plain.request('POST', config.APPLY_URL, headers=h,
                                        body=json.dumps(body, ensure_ascii=False).encode('utf-8'))
        result = resp2.json() or {}
        code = result.get('code')
        if code in (2000, '2000'):
            d = result.get('data') or {}
            queue = d.get('queueInfo') or d.get('queueInfoVO') or {}
            return {'ok': True,
                    'message': queue.get('notifyMessage') or '申请成功',
                    'data': d}
        return {'ok': False,
                'message': result.get('message') or result.get('msg') or '申请失败',
                'code': code,
                'data': result.get('data')}
    except Exception as e:
        return {'ok': False, 'message': '申请人工客服失败：%s' % e}
