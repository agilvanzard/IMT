# -*- coding: utf-8 -*-
"""
在线客服模块 —— 常量与路由映射
================================
来源：签名模块 `签名模块` 里的 `Handler._proxy_customer_service`
（Cython/py 字节码整理后整理）。

原理：i茅台 官方在线客服是 h5.moutai519.com.cn 上的一个 H5 应用，
本模块用「本地反代 + 资源路径改写 + Cookie 注入」把客服页面嵌进管理界面，
并且把账号的登录态（MT-Token-Wap / MT-Device-ID-Wap / BS-DVID）带进去。

三个上游域名（平台里用 base64+rot13 藏起来，这里直接给出）：
    /cs/      -> https://h5.moutai519.com.cn       （页面/接口）
    /cs-fe/   -> https://fe.moutai519.com.cn       （前端静态资源）
    /cs-res/  -> https://resource.moutai519.com.cn （图片/字体/wasm）
"""
H5_HOST = 'https://h5.moutai519.com.cn'
FE_HOST = 'https://fe.moutai519.com.cn'
RES_HOST = 'https://resource.moutai519.com.cn'

# 这些前缀的路径属于「接口」，需要带账号 H5 签名（走内核 h5_simple_get/post）
API_PREFIXES = ('/mt-customer/', '/kue/', '/mt-kfkm/', '/mt-resource/')
# 这些前缀的路径直接拼到 h5 域名后面（其余非接口路径要补 /mt 前缀）
ROOT_PREFIXES = ('/mt-customer/', '/kue/', '/mt-kfkm/', '/mt-resource/', '/resource/')

LOCAL_CS = '/cs/'
LOCAL_FE = '/cs-fe/'
LOCAL_RES = '/cs-res/'

# 请求上游要用的伪装 UA（平台里也是 base64+rot13 藏的）
UA = ('Mozilla/5.0 (Linux; Android 14; 22081212C Build/UKQ1.230917.001; wv) '
      'AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/122.0.6261.64 '
      'Mobile Safari/537.36 moutaiapp/1.9.20')

REFERER = 'https://h5.moutai519.com.cn/mt/im'

# 账号登录态注入位置
COOKIE_TOKEN = 'MT-Token-Wap'          # 值 = 账号 JWT token
COOKIE_DEVICE = 'MT-Device-ID-Wap'     # 值 = 设备 raw_id
HEADER_BS_DVID = 'BS-DVID'             # 值 = 账号记录里的 bs_dvid

# 人工客服接口（平台 /api/customer/apply）
STATUS_URL = H5_HOST + '/mt-customer/api/user/service/status'
APPLY_URL = H5_HOST + '/mt-customer/api/user/applyStaff'

# 参与改写的文本类型
TEXT_MIME_HINTS = ('text/html', 'text/css', 'javascript', 'json', 'text/plain',
                   'text/xml', 'application/xml')


def route(path):
    """本地路径 -> (上游完整 URL, 是否接口请求)

    与内核 `_proxy_customer_service` 的路由规则一致：
      /cs-fe/xxx  -> fe 域名
      /cs-res/xxx -> resource 域名
      /cs/xxx     -> h5 域名；命中 ROOT_PREFIXES 直接拼，否则补 /mt 前缀
    """
    # 客服页前端 JS 直接请求 /mt-customer/api/*（不带 /cs 前缀）→ 转发 h5 域名（接口需签名）
    if path.startswith(('/mt-customer/', '/kue/', '/mt-kfkm/', '/mt-resource/')):
        # 客服接口用 plain（cookie 直带）转发；签名通道会 502
        return H5_HOST + path, False
    if path.startswith(LOCAL_FE):
        real = path[len(LOCAL_FE) - 1:]
        return FE_HOST + real, False
    if path.startswith(LOCAL_RES):
        real = path[len(LOCAL_RES) - 1:]
        return RES_HOST + real, False
    real = path[len(LOCAL_CS) - 1:] if path.startswith(LOCAL_CS) else '/im'
    if not real:
        real = '/im'
    is_api = real.startswith(API_PREFIXES)
    if real.startswith(ROOT_PREFIXES):
        return H5_HOST + real, is_api
    return H5_HOST + '/mt' + real, is_api
