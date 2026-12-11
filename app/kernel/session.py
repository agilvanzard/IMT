# -*- coding: utf-8 -*-
"""
i茅台 H5 域会话（纯 Python）
============================
订单/物流/发票等走 H5 域（h5.moutai519.com.cn），校验规则与 APP 域不同：

* Cookie:  MT-Token-Wap=<H5 JWT>; MT-Device-ID-Wap=<JWT.deviceId>; YX_SUPPORT_WEBP=1
* 关键点:  MT-Device-ID-Wap 必须等于 MT-Token-Wap 里 JWT 的 deviceId，
           否则平台返回 401 4011 [ianus-token-auth] device id inconsistency（实测）
* Referer: https://h5.moutai519.com.cn/mt/order/list?appConfig=1_0_2&status=-1
"""
import base64
import json
import time

from . import protocol as P

H5_ORDER_LIST = '/xhr/front/trade/order/list/get'
H5_ORDER_DETAIL = '/xhr/front/trade/order/detail/get'
H5_CANCEL_REASONS = '/xhr/front/trade/order/ops/cancel/reason/query'
H5_CANCEL = '/xhr/front/trade/order/ops/cancel'
H5_CONFIRM = '/xhr/front/trade/order/ops/confirm'
H5_UPDATE = '/xhr/front/trade/order/ops/update'
H5_LOGISTICS = '/xhr/front/trade/order/logistics/query'
H5_PICKUP_CODE = '/xhr/front/trade/pickupCode/get'
H5_INVOICE_SUPPLY = '/xhr/front/trade/invoice/supply'
H5_INVOICE_INFO = '/xhr/front/trade/invoice/info'


def jwt_claims(token):
    """解析 JWT payload（不校验签名，只取 claims）"""
    p = str(token).split('.')[1]
    p += '=' * (-len(p) % 4)
    return json.loads(base64.urlsafe_b64decode(p))


def jwt_device_id(token):
    try:
        return jwt_claims(token).get('deviceId') or ''
    except Exception:
        return ''


# H5 端固定头模板（逐字取自原有实现实测请求；device-id/BS-DVID 后缀是 H5 页面模板常量）
H5_UA = ('Mozilla/5.0 (Linux; Android 34; Pixel 7 Build/TQ3A.230901.001; wv) '
         'AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/120.0.6099.230 '
         'Mobile Safari/537.36 moutaiapp/1.9.20 device-id/561ae3d7106771ba '
         'BS-DVID/025fc648f6d2e9f9cd9b-79130f452fe8ffb9eaf7d719a00aa3-850698f4cb-ce1235d32e')


def h5_headers(wap_token, referer=None):
    """构造 H5 请求头（与原有实现完全一致的模板；Cookie 里 deviceId 与 token 强制对齐）"""
    dev = jwt_device_id(wap_token)
    return {
        'User-Agent': H5_UA,
        'Referer': referer or 'https://h5.moutai519.com.cn/mt/order/list?appConfig=1_0_2&status=-1',
        'x-csrf-token': 'null',
        'X-Requested-With': 'XMLHttpRequest',
        'MT-APP-Version': P.APP_VERSION,
        'content-type': 'application/json',
        'accept': 'application/json, text/javascript, */*; q=0.01',
        'cache-control': 'no-cache',
        'sec-ch-ua': '"Android WebView";v="117", "Not;A=Brand";v="8", "Chromium";v="117"',
        'sec-ch-ua-mobile': '?1',
        'sec-ch-ua-platform': '"Android"',
        'Sec-Fetch-Site': 'same-origin',
        'Sec-Fetch-Mode': 'cors',
        'Sec-Fetch-Dest': 'empty',
        'Accept-Encoding': 'identity',
        'Accept-Language': 'zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7',
        'Cookie': 'MT-Token-Wap=%s; MT-Device-ID-Wap=%s; YX_SUPPORT_WEBP=1' % (wap_token, dev),
    }


def h5_request(method, path, wap_token, body=None, referer=None, params=None, timeout=25):
    """H5 域请求；返回 (status, dict)"""
    import urllib.request
    import urllib.error
    import urllib.parse
    url = P.H5_HOST + path
    if params:
        url += ('&' if '?' in url else '?') + urllib.parse.urlencode(params)
    h = h5_headers(wap_token, referer)
    data = json.dumps(body, ensure_ascii=False).encode('utf-8') if body is not None else None
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode('utf-8', 'ignore')
            try:
                return r.status, json.loads(raw)
            except Exception:
                return r.status, {'raw': raw[:1000]}
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode('utf-8', 'ignore'))
        except Exception:
            return e.code, {'raw': str(e)[:200]}
    except Exception as e:
        return 0, {'error': '%s: %s' % (type(e).__name__, e)}


def order_list(wap_token, page=1, size=20):
    st, resp = h5_request('GET', H5_ORDER_LIST, wap_token)
    return st, resp


def order_detail(wap_token, order_id):
    return h5_request('GET', H5_ORDER_DETAIL + '?orderId=%s' % order_id, wap_token)


def order_logistics(wap_token, order_id):
    import time as _t
    return h5_request('GET', H5_LOGISTICS + '?orderId=%s&__timestamp=%s'
                      % (order_id, int(_t.time() * 1000)), wap_token)


def order_confirm(wap_token, order_id):
    return h5_request('POST', H5_CONFIRM, wap_token, body={'orderId': order_id})


def order_cancel(wap_token, order_id, reason, order_status=0):
    # 平台要求 orderStatus（订单状态码），缺了会返回 4030 "取消请求失败"
    return h5_request('POST', H5_CANCEL, wap_token,
                      body={'orderId': order_id, 'reason': reason,
                            'orderStatus': order_status})


def order_cancel_reasons(wap_token, order_id):
    return h5_request('GET', H5_CANCEL_REASONS + '?orderId=%s' % order_id, wap_token)


def order_update(wap_token, payload):
    return h5_request('POST', H5_UPDATE, wap_token, body=payload)


def order_receipt(wap_token, order_id, rtype='take'):
    return h5_request('GET', H5_PICKUP_CODE + '?orderId=%s&type=%s' % (order_id, rtype),
                      wap_token)


def invoice_supply(wap_token, payload):
    return h5_request('POST', H5_INVOICE_SUPPLY, wap_token, body=payload)


def invoice_info(wap_token, order_id):
    return h5_request('GET', H5_INVOICE_INFO + '?orderId=%s' % order_id, wap_token)


def h5_send_code(mobile):
    """H5 域发码（绑 H5 会话用）"""
    body = P.send_code_body(str(mobile))
    return h5_request('POST', P.SEND_CODE_PATH, '', body=body,
                      referer='https://h5.moutai519.com.cn/')


def h5_login(mobile, vcode):
    """H5 域登录 → 拿 MT-Token-Wap"""
    body = P.login_body(str(mobile), str(vcode))
    st, resp = h5_request('POST', P.LOGIN_PATH, '', body=body,
                          referer='https://h5.moutai519.com.cn/')
    n = P.normalize_login(resp)
    if n['ok'] and n['token']:
        # H5 登录成功：wap token 即 JWT；deviceId 从中解析
        n['wap_token'] = n['token']
        n['wap_device_id'] = jwt_device_id(n['token'])
    return st, n


# ------------------------------------------------------------------ #
# 收货地址（H5 域，与 address.recovered 端点一致）
# ------------------------------------------------------------------ #
def address_list(wap_token, v2=True):
    path = '/xhr/front/user/address/ship/query/v2' if v2 else \
        '/xhr/front/user/address/ship/query'
    return h5_request('GET', path, wap_token, params={'type': 1},
                      referer='https://h5.moutai519.com.cn/mt/address/list')


def address_upsert(wap_token, addr):
    body = {
        'name': (addr.get('name') or '').strip(),
        'mobile': addr.get('mobile', ''),
        'provinceName': addr.get('provinceName', ''), 'provinceId': addr.get('provinceId', ''),
        'cityName': addr.get('cityName', ''), 'cityId': addr.get('cityId', ''),
        'districtName': addr.get('districtName', ''), 'districtId': addr.get('districtId', ''),
        'townId': addr.get('townId', ''), 'townName': addr.get('townName', ''),
        'buildingNumber': addr.get('buildingNumber', ''),
        'address': addr.get('address', ''),
        'latitude': addr.get('latitude', ''), 'longitude': addr.get('longitude', ''),
        'addressType': addr.get('addressType', 1), 'isDefault': addr.get('isDefault', 0),
    }
    if addr.get('shipAddressId'):
        body['shipAddressId'] = addr['shipAddressId']
    return h5_request('POST', '/xhr/front/user/address/ship/upsert', wap_token, body=body,
                      referer='https://h5.moutai519.com.cn/mt/address/edit')


def address_delete(wap_token, ship_address_id):
    return h5_request('POST', '/xhr/front/user/address/ship/delete', wap_token,
                      body={'shipAddressId': ship_address_id},
                      referer='https://h5.moutai519.com.cn/mt/address/list')


# ------------------------------------------------------------------ #
# 实名 / 找回身份（APP 域端点）
# ------------------------------------------------------------------ #
REALNAME_INFO = '/xhr/front/user/getRealNameAuthInfo'
REALNAME_SUBMIT = '/xhr/front/user/realNameAuth'
FIND_IDENTITY_INFO = '/xhr/front/user/getFindIdentityInfo'
FIND_IDENTITY_SUBMIT = '/xhr/front/user/findIdentity'


def realname_info(cli):
    """查实名状态；cli 为 kernel.client.IMTLocal（已带账号记录）"""
    return cli.app_post(REALNAME_INFO, body={}, token=cli.token)


def realname_submit(cli, user_name, id_code):
    return cli.app_post(REALNAME_SUBMIT,
                        body={'userName': user_name, 'idCode': id_code},
                        token=cli.token)


def find_identity_info(cli):
    return cli.app_get(FIND_IDENTITY_INFO, token=cli.token)


def find_identity_submit(cli, user_name, id_code):
    return cli.app_post(FIND_IDENTITY_SUBMIT,
                        body={'userName': user_name, 'idCode': id_code},
                        token=cli.token)
