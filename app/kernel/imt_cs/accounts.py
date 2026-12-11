# -*- coding: utf-8 -*-
"""
账号数据读取
============
从 `%USERPROFILE%\\.imaotai\\accounts.json` 里按手机号取一条账号记录，
拿出客服页面需要的三样东西：

    token        -> Cookie MT-Token-Wap
    device_id_raw-> Cookie MT-Device-ID-Wap（没有的话用 make_device_token 反推不了，只能为空）
    bs_dvid      -> 请求头 BS-DVID

兼容老版本「扁平格式」和外来的 camelCase 字段。
"""
import json
import os

DEFAULT_PATH = os.path.join(os.path.expanduser('~'), '.imaotai', 'accounts.json')

FIELD_ALIASES = {
    'token': ('token',),
    'cookie': ('cookie',),
    'user_id': ('user_id', 'imtUserId', 'userId'),
    'device_id_raw': ('device_id_raw', 'device_id'),
    'mt_device_id': ('mt_device_id', 'deviceId'),
    'bs_dvid': ('bs_dvid', 'bsDvid'),
    'ua': ('ua', 'uaRaw'),
    'screen': ('mt_rs', 'mtRs'),
    'device_profile_json': ('device_profile_json', 'deviceProfileJson'),
    'mobile': ('mobile', 'phone'),
    'user_name': ('user_name', 'name'),
}


def _pick(rec, keys, default=''):
    for k in keys:
        v = rec.get(k)
        if v not in (None, ''):
            return v
    return default


class AccountStore(object):
    def __init__(self, path=None):
        self.path = path or DEFAULT_PATH
        self._cache = None

    def load(self):
        try:
            with open(self.path, encoding='utf-8') as f:
                data = json.load(f)
            return data if isinstance(data, list) else (data.get('accounts') or [])
        except Exception:
            return []

    def find(self, mobile):
        """返回 {token, device_id_raw, bs_dvid, ua, screen, device_profile_json, ...} 或 None"""
        mobile = str(mobile or '').strip()
        if not mobile:
            return None
        for rec in self.load():
            if str(_pick(rec, ('mobile', 'phone'))) != mobile:
                continue
            out = {'mobile': mobile, 'record': rec}
            for k, aliases in FIELD_ALIASES.items():
                out[k] = _pick(rec, aliases, '')
            return out
        return None

    def mobiles(self):
        return [str(_pick(r, ('mobile', 'phone'))) for r in self.load()
                if _pick(r, ('mobile', 'phone'))]
