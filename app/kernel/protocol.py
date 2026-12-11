# -*- coding: utf-8 -*-
"""
i茅台 APP 端协议常量与签名工具（纯 Python，无第三方依赖）
=========================================================
以下为平台接口协议常量（由协议分析整理）


* 发码：POST {API_HOST}/xhr/front/user/register/vcode
        body = {"md5": md5(CODE_SALT + mobile + timestamp_ms), "mobile": ..., "timestamp": "毫秒"}
* 登录：POST {API_HOST}/xhr/front/user/register/login
        body = {"vCode": "...", "mobile": "...", "ydToken": "", "ydLogId": ""}
        响应成功时 data 里带 token（JWT）与 cookie
* 用户信息：GET {API_HOST}/xhr/front/user/info   （Header: MT-Token: <JWT>）

关于 `MT-*` 请求头（APP 端）：
    MT-Token         登录后的 JWT（发码/登录时为 ''）
    MT-Device-ID     设备 ID（登录前为空）
    MT-APP-Version   "1.9.20"
    MT-Bundle-ID     "com.moutai.mall"
    MT-RS            屏幕分辨率 "1080*2340"
    MT-DTIME         设备时间 "Tue Nov 03 09:32:00 GMT+08:00 2026"
    MT-Network-Type  WIFI / 4G
    MT-USER-TAG / MT-DOUBLE / MT-SIM / MT-ACBE / MT-ACB / MT-ACBM   固定 "0"
    MT-R / MT-SN     设备指纹串（"clips_..."，由签名模块生成；实测可省略）
    MT-K / MT-V      登录等场景的签名对（MT-K=毫秒时间戳，MT-V=27 位签名）
                     —— 由签名模块 `build_app_signed_hdr` 生成；实测登录接口省略也能进入业务校验

实测结论（2026-11-03，测试号 13800138000 系列）：
    * 只带 User-Agent + Content-Type → HTTP 482 {"code":4821}（风控：缺 APP 头）
    * 带全 MT-APP-Version/Bundle-ID/RS/DTIME 等 → HTTP 200 {"code":2000}（发码受理）
    * 登录不带 MT-K/MT-V → HTTP 480 {"code":4010,"message":"验证码不正确"}（已被接受，进入业务校验）
"""
import hashlib
import time

API_HOST = 'https://app.moutai519.com.cn'
H5_HOST = 'https://h5.moutai519.com.cn'

SEND_CODE_PATH = '/xhr/front/user/register/vcode'
LOGIN_PATH = '/xhr/front/user/register/login'
USER_INFO_PATH = '/xhr/front/user/info'

CODE_SALT = '2af72f100c356273d46284f6fd1dfc08'   # 来自 core.session.CODE_SALT
APP_VERSION = '1.9.20'
BUNDLE_ID = 'com.moutai.mall'

# 设备指纹串：**实测是签名模块里写死的常量**（换 UA/机型都不变，见 签名模块源码分析.md）
# 平台基础头常量，登录前后一致
MT_R_DEFAULT = 'clips_OlU6TmFRag5rCXwbNAQ/Tz1SKlN8THcecBp/HGhHdw=='
MT_SN_DEFAULT = 'clips_ehwpSC0fLBggRnJAdxYgFiAYLxl9Si5PfEl/TC0afkw='

# 平台返回码（实测）
CODE_OK = 2000
CODE_BAD_VCODE = 4010          # 验证码不正确 / 验证码获取过于频繁 / 重复登录
CODE_RISK_NO_HEADS = 4821      # 风控：缺少 APP 端请求头（HTTP 482）
HTTP_WRAP_480 = 480            # 内核对非 2000 的包装（真实 HTTP 200/480 都可能）

ERROR_HINTS = {
    2000: '成功',
    4010: '业务失败：验证码不正确 / 验证码获取过于频繁 / 重复登录（看 message）',
    4821: '风控拦截：缺少 MT-* APP 请求头（至少要有 MT-APP-Version / MT-Bundle-ID / MT-RS / MT-DTIME）',
    401: '未登录或 Token 与设备不一致',
    480: '平台返回非 2000（imt 会包装成 code=480 message=HTTP error）',
}


def now_dtime():
    """MT-DTIME 格式：Tue Nov 03 09:32:00 GMT+08:00 2026"""
    return time.strftime('%a %b %d %H:%M:%S GMT+08:00 %Y', time.localtime())


def vcode_sign(mobile, timestamp_ms=None):
    """发码签名：md5(CODE_SALT + mobile + timestamp_ms)

    返回 (md5_hex, timestamp_str)
    """
    ts = str(timestamp_ms if timestamp_ms is not None else int(time.time() * 1000))
    raw = CODE_SALT + str(mobile) + ts
    return hashlib.md5(raw.encode('utf-8')).hexdigest(), ts


def send_code_body(mobile, timestamp_ms=None):
    md5, ts = vcode_sign(mobile, timestamp_ms)
    return {'md5': md5, 'mobile': str(mobile), 'timestamp': ts}


def login_body(mobile, vcode):
    """登录 body（实测字段）"""
    return {'vCode': str(vcode), 'mobile': str(mobile), 'ydToken': '', 'ydLogId': ''}


def normalize_login(resp):
    """把登录响应归一化成 {'ok', 'code', 'message', 'token', 'cookie', 'raw'}

    平台成功时 token 通常出现在 data.token，cookie 在 data.cookie（不同版本字段可能变），
    这里把常见位置都扫一遍，拿不到就返回空串，原始响应仍完整保留。
    """
    out = {'ok': False, 'code': None, 'message': '', 'token': '', 'cookie': '', 'raw': resp}
    if not isinstance(resp, dict):
        out['message'] = str(resp)[:200]
        return out
    code = resp.get('code')
    out['code'] = code
    out['ok'] = code in (CODE_OK, '2000', 0, 200, '0', '200')
    out['message'] = str(resp.get('message') or resp.get('msg') or '')
    data = resp.get('data')
    if not isinstance(data, dict):
        data = resp if isinstance(resp, dict) else {}
    for k in ('token', 'accessToken', 'mtToken'):
        if isinstance(data.get(k), str) and data[k]:
            out['token'] = data[k]
            break
    for k in ('cookie', 'cookies', 'mtCookie'):
        if isinstance(data.get(k), str) and data[k]:
            out['cookie'] = data[k]
            break
    if not out['token']:
        # 有的版本把 token 放在 data.headers 里
        hdrs = data.get('headers') if isinstance(data.get('headers'), dict) else {}
        out['token'] = hdrs.get('MT-Token') or hdrs.get('token') or ''
        out['cookie'] = out['cookie'] or hdrs.get('cookie') or hdrs.get('MT-Cookie') or ''
    return out


def hint(code):
    return ERROR_HINTS.get(code) or ERROR_HINTS.get(int(code) if str(code).isdigit() else 0) or '未知返回码'
