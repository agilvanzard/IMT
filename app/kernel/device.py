# -*- coding: utf-8 -*-
"""
设备画像（纯 Python 实现）
==========================
字段与 imt `core/devices.DeviceProfile` 完全一致，这样你既可以用纯 Python 客户端，
也能随时把同一个设备画像喂给签名模块的 `MtSession`（两种模式可互通）。

池子来自 `core/devices` 的内置常量：
    _MFR_POOL   = ['samsung', 'google', 'xiaomi', 'vivo', 'oneplus']
    _MODEL_POOL = ['o1q', 'pixel7', 'cupid', 'v2254a', 'oph2201']
    _SCREEN_POOL= ['1080*2340', '1080*2400', '1080*2176', '1440*3200']
    _UA_POOL    = [(sdk, 机型, build, webview版本), ...]
"""
import json
import random
import secrets
import time
import uuid

MFR_POOL = ['samsung', 'google', 'xiaomi', 'vivo', 'oneplus']
MODEL_POOL = ['o1q', 'pixel7', 'cupid', 'v2254a', 'oph2201']
SCREEN_POOL = ['1080*2340', '1080*2400', '1080*2176', '1440*3200']
UA_POOL = [
    (14, 'SM-G991B', 'UP1A.231005.007', '124.0.6367.179'),
    (13, 'Pixel 7', 'TQ3A.230901.001', '120.0.6099.230'),
    (14, '22081212C', 'UKQ1.230917.001', '122.0.6261.64'),
    (13, 'V2254A', 'TP1A.220624.014', '119.0.6045.193'),
    (14, 'CPH2465', 'RKQ1.231205.001', '124.0.6367.179'),
]


def now_dtime():
    return time.strftime('%a %b %d %H:%M:%S GMT+08:00 %Y', time.localtime())


class DeviceProfile(object):
    """一条安卓设备画像（字段名与平台一致）"""

    __slots__ = ('aid', 'di', 'sdk', 'api_level', 'mfr', 'model', 'screen',
                 'bs_dvid', 'btime', 'raw_id', 'simple_ua', 'webview_ua')

    def __init__(self, aid='', di=0, sdk=14, api_level=34, mfr='samsung',
                 model='o1q', screen='1080*2340', bs_dvid='', btime='',
                 raw_id='', simple_ua='', webview_ua=''):
        self.aid = aid
        self.di = di
        self.sdk = sdk
        self.api_level = api_level
        self.mfr = mfr
        self.model = model
        self.screen = screen
        self.bs_dvid = bs_dvid
        self.btime = btime or now_dtime()
        self.raw_id = raw_id
        self.simple_ua = simple_ua or 'android;%d;%s;%s' % (sdk, mfr, model)
        self.webview_ua = webview_ua or (
            'Mozilla/5.0 (Linux; Android %d; %s Build/%s; wv) AppleWebKit/537.36 '
            '(KHTML, like Gecko) Version/4.0 Chrome/%s Mobile Safari/537.36 '
            'moutaiapp/1.9.20 device-id/' % (14 if api_level == 34 else 13,
                                             model.upper(), 'BUILD', '124.0.6367.179'))

    # ---- 序列化：与 imt 的 to_record()['device'] 同构 ----
    def to_dict(self):
        return {k: getattr(self, k) for k in self.__slots__}

    @classmethod
    def from_dict(cls, d):
        d = d or {}
        obj = cls(**{k: d.get(k) for k in cls.__slots__ if k in d and d.get(k) is not None})
        return obj

    def __repr__(self):
        return 'DeviceProfile(%s/%s, android %d, %s)' % (
            self.mfr, self.model, 14 if self.api_level == 34 else 13, self.screen)


def random_device(seed=None):
    """随机造一条设备画像（对齐 imt 的随机逻辑）

    注意：raw_id 必须生成（uuid4().hex，32 位）——它是设备根标识，
    MT-Device-ID（clips_...）由它链式派生，缺了它登录后的设备一致性就断了。
    """
    if seed is not None:
        random.seed(seed)
    sdk, model_name, build, webview = random.choice(UA_POOL)
    idx = min(random.randrange(len(MFR_POOL)), len(MFR_POOL) - 1)
    return DeviceProfile(
        aid=uuid.uuid4().hex[:16],
        di=random.randrange(0, 3),
        sdk=sdk,
        api_level=34 if sdk == 14 else 33,
        mfr=MFR_POOL[idx],
        model=MODEL_POOL[random.randrange(len(MODEL_POOL))],
        screen=SCREEN_POOL[random.randrange(len(SCREEN_POOL))],
        # BS-DVID：设备验证标识，参考格式 "3xP_" + 86 位 base64url（共 90 字符）
        bs_dvid='3xP_' + secrets.token_urlsafe(64),
        btime=now_dtime(),
        raw_id=uuid.uuid4().hex,
        simple_ua='android;%d;%s;%s' % (sdk, MFR_POOL[idx], MODEL_POOL[idx]),
        webview_ua=(
            'Mozilla/5.0 (Linux; Android %d; %s Build/%s; wv) AppleWebKit/537.36 '
            '(KHTML, like Gecko) Version/4.0 Chrome/%s Mobile Safari/537.36 '
            'moutaiapp/1.9.20 device-id/' % (14 if sdk == 14 else 13, model_name,
                                             build, webview)),
    )


def from_account_record(rec):
    """从 accounts.json 记录里读取设备画像（跨模式复用同一设备）

    注意：老版本记录是「扁平格式」——bs_dvid / ua / mt_rs / did / device_id_raw 都在顶层，
    device_profile_json 里反而没有 bs_dvid。所以这里既读嵌套，也兜底读顶层，
    否则 bs_dvid 会丢，APP 请求头里就不会带 BS-DVID。
    """
    rec = rec or {}
    d = rec.get('device') if isinstance(rec.get('device'), dict) else None
    if not d and rec.get('device_profile_json'):
        try:
            d = json.loads(rec['device_profile_json'])
        except Exception:
            d = None
    prof = DeviceProfile.from_dict(d) if d else random_device()

    # ---- 顶层扁平字段兜底（老账号格式）----
    if rec.get('bs_dvid'):
        prof.bs_dvid = rec['bs_dvid']
    if rec.get('ua'):
        prof.simple_ua = rec['ua']
    if rec.get('mt_rs'):
        prof.screen = rec['mt_rs']
    if rec.get('device_id_raw') and not prof.raw_id:
        prof.raw_id = rec['device_id_raw']
    if rec.get('did') and not prof.aid:
        prof.aid = rec['did']

    # ---- deviceHeaders 兜底（新版记录把设备全放在这里）----
    dh = rec.get('deviceHeaders') if isinstance(rec.get('deviceHeaders'), dict) else {}
    if dh.get('deviceIdPlain') and not prof.raw_id:
        prof.raw_id = dh['deviceIdPlain']
    if dh.get('simpleUserAgent'):
        prof.simple_ua = dh['simpleUserAgent']
    if dh.get('userAgent'):
        prof.webview_ua = dh['userAgent']
    if dh.get('mtRs'):
        prof.screen = dh['mtRs']
    if dh.get('bsDvid'):
        prof.bs_dvid = dh['bsDvid']
    return prof
