# -*- coding: utf-8 -*-
"""
HTTP 服务（纯 Python）：i茅台管理器 主服务
==========================================
- 静态资源：app/web/（前端）
- API：/api/*（账号 / 发码登录 / 订单 / 代理 / 授权恒放行）
- 数据目录：程序根/.imaotai/
"""
import json
import os
import re
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import account_store as store
from . import manager
from . import proxy_pool
from . import session as H5

WEB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web')
APP_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

STATIC_TYPES = {
    '.html': 'text/html; charset=utf-8',
    '.js': 'application/javascript; charset=utf-8',
    '.css': 'text/css; charset=utf-8',
    '.png': 'image/png',
    '.ico': 'image/x-icon',
    '.json': 'application/json; charset=utf-8',
    '.svg': 'image/svg+xml',
    '.woff': 'font/woff',
    '.woff2': 'font/woff2',
}


def ok(data=None, message=''):
    return {'ok': True, 'data': data, 'message': message}


def fail(message, code=0, remote=None):
    return {'ok': False, 'message': message, 'remote': remote}


def _resolve_proxy(proxy_url, rec=None):
    try:
        _g = store.load_proxy_config()
        _mode = str((_g or {}).get('mode') or '').lower()
        if _mode == 'none':
            return None                    # 本地直连
        if _mode == 'static' and not proxy_url:
            _sa = str((_g or {}).get('staticAddr') or '').strip()
            if _sa:
                return _sa if '://' in _sa else ('http://' + _sa)
    except Exception:
        pass
    """把前端的代理选择解析成实际代理 URL：''=直连 '__pool__'=代理池"""
    if not proxy_url:
        return ''
    if proxy_url == '__pool__':
        return proxy_pool.get_proxy()
    if proxy_url.startswith('http'):
        return proxy_url
    return ''


def _body_dict(handler):
    ln = int(handler.headers.get('Content-Length') or 0)
    if ln <= 0:
        return {}
    try:
        return json.loads(handler.rfile.read(ln).decode('utf-8', 'ignore'))
    except Exception:
        return {}


def _m(handler):
    m = re.match(r'/api/account/([^/]+)', handler.path)
    return urllib.parse.unquote(m.group(1)) if m else ''


# 内置 H5 会话（与主程序内核内置会话一致，按 userId 匹配；2026-12-11 到期）
BUILTIN_H5_SESSIONS = {}   # 内置会话（开源版已清空）


def _wap_token(mobile):
    rec = store.find_account(mobile)
    if not rec:
        return ''
    tok = rec.get('wap_token') or rec.get('h5_token') or ''
    if not tok:
        # 导入的账号记录里 cookie 字段就是该账号自己的 token —— 同一实现，
        # 平台 H5 域接受账号自身 token 当 MT-Token-Wap（实测：导入号全部订单可查）
        ck = str(rec.get('cookie') or '').strip()
        if ck.count('.') == 2:
            tok = ck
    if not tok:
        try:
            tok = BUILTIN_H5_SESSIONS.get(int(rec.get('userId') or 0)) or ''
        except Exception:
            tok = ''
    return tok


def _h5_guard(mobile):
    """H5 会话缺失时统一返回可读错误"""
    if not _wap_token(mobile):
        return fail('该账号还没有 H5 会话：请先在「添加账号」里发码登录（会自动绑定 H5）', code=4011)
    return None




# ==================== iMT 订单结构扁平化 ====================
def _imt_order_flat(o):
    """平台订单 -> iMT 前端需要的扁平结构：
    statusDesc/statusCode/goods[{name,count}]/storeName/priceText。"""
    if not isinstance(o, dict):
        return o
    x = dict(o)
    st = o.get('status')
    if isinstance(st, dict):
        x['statusDesc'] = str(st.get('statusDesc') or '')
        x['statusCode'] = st.get('status')
    else:
        if not x.get('statusDesc'):
            x['statusDesc'] = str(st or '')
        x.setdefault('statusCode', x.get('statusCode'))
    items = o.get('orderCartItemList') or o.get('items') or []
    goods = []
    for it in items:
        if not isinstance(it, dict):
            continue
        goods.append({'name': it.get('spuName') or it.get('skuName') or it.get('name') or '',
                      'count': it.get('count') or 1,
                      'price': it.get('showActualPrice') or ''})
    x['goods'] = goods
    store = o.get('store')
    if isinstance(store, dict):
        x['storeName'] = store.get('storeName') or store.get('name') or ''
    if not x.get('storeName'):
        x['storeName'] = x.get('storeName') or ''
    x['priceText'] = o.get('showActualPrice') or o.get('priceText') or ''
    return x


def _imt_order_detail_flat(d):
    """订单详情扁平化：补 iMT 6.7.0 renderDetail 需要的所有字段。
    price{itemTotal,freight,real,total} / address{name,mobile,fullAddress}
    / store{name,address,phone,openTime,deliveryTag} / invoice{showElect,showSaleDoc}
    / canUpdate,canCancel,canConfirm / timeline / note
    """
    if not isinstance(d, dict):
        return d
    x = _imt_order_flat(d)

    # ---- 金额 ----
    opi = d.get('orderPriceInfo') if isinstance(d.get('orderPriceInfo'), dict) else {}
    pr = x.get('price') if isinstance(x.get('price'), dict) else {}
    total = (opi.get('realPriceDesc') or opi.get('itemTotalPriceDesc')
             or (d.get('price') if isinstance(d.get('price'), str) else '')
             or pr.get('itemTotal') or '')
    real = opi.get('realPriceDesc') or total
    pr['itemTotal'] = opi.get('itemTotalPriceDesc') or total
    pr['total'] = total
    pr['real'] = real
    pr['freight'] = opi.get('freightPriceDesc') or pr.get('freight') or '￥0.00'
    pr['discount'] = opi.get('deductFreightPriceDesc') or pr.get('discount') or '￥0.00'
    x['price'] = pr
    if not x.get('priceText'):
        x['priceText'] = total

    # ---- 收货地址 ----
    ua = d.get('userAddressTO') if isinstance(d.get('userAddressTO'), dict) else {}
    if ua:
        parts = [ua.get('provinceName'), ua.get('cityName'),
                 ua.get('districtName'), ua.get('address')]
        full = ''.join([p for p in parts if p])
        # 平台多数订单只给 fullAddress（没有省市区拆分字段）
        if not full:
            full = ua.get('fullAddress') or ua.get('addressDetail') or ''
        x['address'] = {
            'name': ua.get('name') or ua.get('receiverName') or d.get('pickUpUserName') or '',
            'mobile': ua.get('mobile') or ua.get('phone') or d.get('pickUpUserMobile') or '',
            'fullAddress': full,
        }
    else:
        x['address'] = {'name': d.get('pickUpUserName') or '',
                        'mobile': d.get('pickUpUserMobile') or '',
                        'fullAddress': ''}

    # ---- 门店 ----
    st = d.get('storeInfoTO') if isinstance(d.get('storeInfoTO'), dict) else {}
    if st:
        x['store'] = {
            'name': st.get('storeName') or '',
            'address': st.get('storeAddress') or '',
            'phone': st.get('phone') or '',
            'openTime': st.get('storeOpenTimeDesc') or '',
            'deliveryTag': st.get('deliveryTag') or '',
        }
        if not x.get('storeName'):
            x['storeName'] = st.get('storeName') or ''
    else:
        x.setdefault('store', {'name': x.get('storeName') or '', 'address': '',
                               'phone': '', 'openTime': '', 'deliveryTag': ''})

    # ---- 发票按钮 ----
    oi = d.get('orderInvoice') if isinstance(d.get('orderInvoice'), dict) else {}
    ds = d.get('detailShow') if isinstance(d.get('detailShow'), dict) else {}
    x['invoice'] = {
        'showElect': bool(ds.get('showElectInvoice') or oi.get('showElect')
                          or oi.get('canElect') or oi.get('invoiceInit', {}).get('invoiceEnable')),
        'showSaleDoc': bool(ds.get('showSaleDoc') or oi.get('showSaleDoc')
                            or oi.get('canSaleDoc')),
        'canReapply': bool(ds.get('showInvoiceReapply') or oi.get('enableReapplyInvoice')),
        'raw': oi}

    # ---- 操作按钮 ----
    x['canUpdate'] = bool(d.get('canUpdate'))
    x['canCancel'] = bool(d.get('canCancel'))
    x['canConfirm'] = bool(d.get('canConfirmOrder'))
    x['note'] = d.get('note') or ''
    # ---- 进度 ----
    tl = []
    for step in (d.get('orderCancelStepList') or []):
        if isinstance(step, dict):
            tl.append({'time': step.get('time') or step.get('createTime') or 0,
                       'msg': step.get('desc') or step.get('message') or ''})
    x['timeline'] = tl
    return x

# ==================== 前端兼容层 ====================
_IMT_PROGRESS = {'done': 0, 'total': 0, 'running': False}


def _imt_batch_run(mobiles, fn):
    """后台逐个执行，前端轮询 /api/refresh_status_progress 看进度。"""
    import threading
    mobiles = [str(x) for x in (mobiles or []) if x]
    _IMT_PROGRESS['done'] = 0
    _IMT_PROGRESS['total'] = len(mobiles)
    _IMT_PROGRESS['running'] = True

    def _worker():
        for m in mobiles:
            try:
                fn(m)
            except Exception:
                pass
            _IMT_PROGRESS['done'] += 1
        _IMT_PROGRESS['running'] = False

    threading.Thread(target=_worker, daemon=True).start()



# ==================== 订单物流批量查询（iMT 6.7.0 order_logistics） ====================
_OL_STATE = {'done': 0, 'total': 0, 'running': False, 'results': []}
_OL_STATS = {'total': 0}
_OL_LOCK = __import__('threading').Lock()


def _ol_steps_text(steps):
    """物流 steps -> 一行轨迹文本（最新在前）。"""
    if not isinstance(steps, list):
        return ''
    parts = []
    for st in steps:
        if not isinstance(st, dict):
            continue
        d = str(st.get('time') or st.get('date') or '')
        c = str(st.get('context') or st.get('desc') or st.get('status') or '')
        if c:
            parts.append((d + ' ' + c).strip())
    return ' | '.join(parts[:6])


def _ol_item(mobile, proxy=''):
    """查一个账号：默认地址 + 最近订单 + 物流。"""
    out = {'mobile': mobile, 'ok': False, 'msg': '', 'waybill': '',
           'receiver_phone': '', 'receiver': '', 'qty': '', 'goods': '',
           'address': '', 'track': '', 'status': ''}
    tok = _wap_token(mobile)
    if not tok:
        out['msg'] = '无 H5 会话'
        return out
    # 默认地址（收件人/电话/地址）
    try:
        ast, aresp = H5.address_list(tok)
        if ast == 200 and aresp.get('code') == 2000:
            al = (aresp.get('data') or {}).get('list') or []
            if al:
                a = al[0]
                for x in al:
                    if str(x.get('isDefault')) in ('1', 'True', 'true'):
                        a = x
                        break
                out['receiver'] = str(a.get('name') or a.get('receiverName') or '')
                out['receiver_phone'] = str(a.get('mobile') or a.get('phone') or '')
                parts = [a.get('provinceName'), a.get('cityName'),
                         a.get('districtName'), a.get('address')]
                out['address'] = ''.join([p for p in parts if p])
    except Exception:
        pass
    # 订单列表
    try:
        st, resp = H5.order_list(tok, 1, 20)
    except Exception as e:
        out['msg'] = '查订单异常: %s' % str(e)[:40]
        return out
    if not (st == 200 and resp.get('code') == 2000):
        out['msg'] = str(resp.get('message') or '查订单失败')[:40]
        return out
    orders = ((resp.get('data') or {}).get('orderList') or [])
    if not orders:
        out['msg'] = '无订单'
        out['ok'] = True
        out['status'] = '无订单'
        return out
    o = orders[0]
    stt = o.get('status') if isinstance(o.get('status'), dict) else {}
    out['status'] = str(stt.get('statusDesc') or '')
    out['qty'] = str(o.get('skuCount') or '')
    items = o.get('orderCartItemList') or []
    names = []
    for it in items:
        if isinstance(it, dict):
            names.append('%s x%s' % (it.get('spuName') or it.get('skuName') or '', it.get('count') or 1))
    out['goods'] = ' / '.join(names)[:80]
    # 物流
    try:
        lst, lresp = H5.order_logistics(tok, o.get('orderId'))
        if lst == 200 and lresp.get('code') == 2000:
            ld = lresp.get('data') or {}
            out['waybill'] = str(ld.get('num') or ld.get('waybill') or ld.get('mailNo') or '')
            out['track'] = _ol_steps_text(ld.get('steps') or ld.get('traces') or [])
    except Exception:
        pass
    out['ok'] = True
    return out


def _ol_worker(mobiles, proxy):
    for m in mobiles:
        try:
            item = _ol_item(m, proxy)
        except Exception as e:
            item = {'mobile': m, 'ok': False, 'msg': '异常: %s' % str(e)[:40]}
        with _OL_LOCK:
            _OL_STATE['results'].append(item)
            _OL_STATE['done'] += 1
            _OL_STATS['total'] += 1
    with _OL_LOCK:
        _OL_STATE['running'] = False


def _ol_handle(h, method, p, body):
    """返回 True=已处理。"""
    if p == '/api/order_logistics/stats' and method == 'GET':
        h._send_json(ok({'total': _OL_STATS['total']}))
        return True
    if p == '/api/order_logistics/progress' and method == 'GET':
        with _OL_LOCK:
            h._send_json(ok({'done': _OL_STATE['done'], 'total': _OL_STATE['total'],
                             'running': _OL_STATE['running'],
                             'results': list(_OL_STATE['results'])}))
        return True
    if p == '/api/order_logistics/start' and method == 'POST':
        raw = str(body.get('mobiles') or '')
        mobiles = [x.strip() for x in raw.replace('\r', '\n').split('\n') if x.strip()]
        if not mobiles:
            h._send_json(fail('请提供 mobiles（每行一个手机号）'))
            return True
        with _OL_LOCK:
            if _OL_STATE['running']:
                h._send_json(fail('已有查询在进行中，请稍候'))
                return True
            _OL_STATE.update(done=0, total=len(mobiles), running=True, results=[])
        import threading as _th
        _th.Thread(target=_ol_worker, args=(mobiles, body.get('proxy') or ''),
                   daemon=True).start()
        h._send_json(ok({'total': len(mobiles), 'proxy_pool_size': 0}, '查询已启动'))
        return True
    return False


# ==================== 远程添加账号（手机端 H5 → 电脑端同步） ====================
_RSESS = {}          # session_id -> {phone, step, data, ts}
_RLOCK = __import__('threading').Lock()
_RSESS_TTL = 3600    # 1 小时
_RSESS_FILE = os.path.join(store.DATA_DIR, 'remote_sessions.json')


def _rsess_save():
    """把远程会话落盘（服务重启后仍能继续流程）"""
    try:
        with _RLOCK:
            data = dict(_RSESS)
        os.makedirs(os.path.dirname(_RSESS_FILE), exist_ok=True)
        import json as _j
        with open(_RSESS_FILE, 'w', encoding='utf-8') as f:
            _j.dump(data, f, ensure_ascii=False)
    except Exception:
        pass


def _rsess_load():
    """启动时载入远程会话"""
    try:
        import json as _j
        import time as _t
        with open(_RSESS_FILE, 'r', encoding='utf-8') as f:
            data = _j.load(f)
        now = _t.time()
        with _RLOCK:
            for k, v in (data or {}).items():
                if isinstance(v, dict) and now - float(v.get('ts') or 0) <= _RSESS_TTL:
                    _RSESS[k] = v
    except Exception:
        pass


def _rsess_clean():
    import time as _t
    now = _t.time()
    with _RLOCK:
        for k in [k for k, v in _RSESS.items() if now - v.get('ts', 0) > _RSESS_TTL]:
            _RSESS.pop(k, None)


def _rsess_new(phone):
    import time as _t
    import uuid as _u
    sid = _u.uuid4().hex[:16]
    with _RLOCK:
        _RSESS[sid] = {'phone': str(phone), 'step': 1, 'data': {}, 'ts': _t.time()}
    _rsess_save()
    return sid



# ==================== 表格地址文件解析（xlsx / csv / txt） ====================
def _xlsx_rows(b64):
    """纯标准库解析 xlsx：zip + sharedStrings + sheet1 -> 行列表。"""
    import base64 as _b
    import re as _re
    import zipfile
    from io import BytesIO
    from xml.etree import ElementTree as _ET
    data = _b.b64decode(b64)
    z = zipfile.ZipFile(BytesIO(data))
    ns = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    shared = []
    if 'xl/sharedStrings.xml' in z.namelist():
        root = _ET.fromstring(z.read('xl/sharedStrings.xml'))
        for si in root.findall(ns + 'si'):
            shared.append(''.join(x.text or '' for x in si.iter(ns + 't')))
    sheet_name = 'xl/worksheets/sheet1.xml'
    if sheet_name not in z.namelist():
        cands = [n for n in z.namelist() if n.startswith('xl/worksheets/sheet')]
        if not cands:
            return []
        sheet_name = sorted(cands)[0]
    root = _ET.fromstring(z.read(sheet_name))
    rows = []
    for row in root.iter(ns + 'row'):
        cells = {}
        for c in row.findall(ns + 'c'):
            ref = c.get('r') or ''
            col = _re.match(r'[A-Z]+', ref)
            if not col:
                continue
            idx = 0
            for ch in col.group(0):
                idx = idx * 26 + (ord(ch) - 64)
            v = c.find(ns + 'v')
            txt = ''
            if v is not None and v.text is not None:
                if c.get('t') == 's':
                    try:
                        txt = shared[int(v.text)]
                    except Exception:
                        txt = ''
                else:
                    txt = v.text
            else:
                is_el = c.find(ns + 'is')
                if is_el is not None:
                    txt = ''.join(x.text or '' for x in is_el.iter(ns + 't'))
            cells[idx - 1] = str(txt or '').strip()
        if cells:
            mx = max(cells)
            rows.append([cells.get(i, '') for i in range(mx + 1)])
    return rows


def _parse_addr_file(body):
    """解析地址表格 -> {ok, text, count}。text 每行：手机-姓名-收货手机-详细地址。"""
    import base64 as _b
    import re as _re
    b64 = str(body.get('content') or '')
    ext = str(body.get('ext') or '').lower()
    try:
        raw = _b.b64decode(b64)
    except Exception:
        return {'ok': False, 'message': '文件内容解码失败'}

    lines = []
    if ext in ('xlsx', 'xlsm'):
        try:
            rows = _xlsx_rows(b64)
        except Exception as e:
            return {'ok': False, 'message': 'xlsx 解析失败: %s' % e}
        for row in rows:
            cells = [str(c).strip() for c in row if str(c).strip()]
            if cells:
                lines.append(cells)
    else:
        txt = raw.decode('utf-8', 'ignore')
        if not txt.strip():
            txt = raw.decode('gbk', 'ignore')
        for line in txt.splitlines():
            line = line.strip()
            if not line:
                continue
            parts = [p for p in _re.split(r'[,\uff0c\t;\uff1b|]+', line) if p.strip()]
            if len(parts) == 1:
                parts = [p for p in _re.split(r'[\s]+', line) if p.strip()]
            lines.append(parts)

    out = []
    for cells in lines:
        mobile = name = addr_mobile = ''
        rest = []
        for c in cells:
            c = str(c).strip()
            if not c:
                continue
            if not mobile and _re.fullmatch(r'1\d{10}', c):
                mobile = c
                continue
            if not name and _re.fullmatch(r'[\u4e00-\u9fa5A-Za-z\u00b7\s]{2,20}', c) and not _re.search(r'[\d]', c):
                name = c
                continue
            if not addr_mobile and _re.fullmatch(r'1\d{10}', c):
                addr_mobile = c
                continue
            rest.append(c)
        if not (mobile and name and rest):
            continue
        if not _re.fullmatch(r'1\d{10}', mobile):
            continue
        addr = ' '.join(rest)
        if not addr_mobile:
            addr_mobile = mobile
        out.append('%s-%s-%s-%s' % (mobile, name, addr_mobile, addr))
    if not out:
        return {'ok': False, 'message': '未识别到有效地址（需要 手机号/姓名/收货手机/地址）'}
    return {'ok': True, 'text': '\n'.join(out), 'count': len(out)}

def _remote_handle(h, method, p, body):
    """iMT 远程添加账号接口。返回 True=已处理。"""
    _rsess_clean()
    # 分组（手机端可读）
    if p == '/api/remote/groups' and method == 'GET':
        try:
            g = store.load_groups()
            gl = g.get('groups') if isinstance(g, dict) else []
            if not isinstance(gl, list):
                gl = []
            if not gl:
                # 没有任何分组时自动创建「默认分组」，手机端下拉才有选项
                gl = [{'name': '默认分组', 'count': 0}]
                try:
                    store.save_groups({'groups': gl})
                except Exception:
                    pass
            # 远程页面 JS 期待字符串数组：['默认分组','xiaxia']
            _names = []
            for _g in gl:
                if isinstance(_g, dict):
                    _v = str(_g.get('name') or '')
                elif isinstance(_g, str):
                    _v = _g
                else:
                    _v = ''
                if _v:
                    _names.append(_v)
            # 前端读的是顶层 d.groups（不是 d.data.groups），两个位置都给
            h._send_json({'ok': True, 'groups': _names,
                          'data': {'groups': _names}, 'message': ''})
        except Exception:
            h._send_json({'ok': True, 'groups': ['默认分组'],
                          'data': {'groups': ['默认分组']}, 'message': ''})
        return True
    if p == '/api/remote/report_groups' and method == 'POST':
        h._send_json(ok(None, 'ok'))
        return True
    # 1) 发码
    if p == '/api/remote/send_code' and method == 'POST':
        phone = str(body.get('phone') or body.get('mobile') or '').strip()
        if not phone or len(phone) != 11:
            h._send_json(fail('手机号格式不正确'))
            return True
        try:
            _res = manager.send_code(phone)
            if isinstance(_res, tuple):
                _r = _res[0] if _res else {}
            else:
                _r = _res
            okc = (isinstance(_r, dict) and _r.get('code') == 2000)
            sid = _rsess_new(phone) if okc else ''
            h._send_json(ok({'session_id': sid}, '验证码已发送') if okc
                         else fail((_r or {}).get('message') or '发送失败'))
        except Exception as e:
            h._send_json(fail('发码异常: %s' % e))
        return True
    # 2) 登录并暂存
    if p == '/api/remote/login' and method == 'POST':
        phone = str(body.get('phone') or body.get('mobile') or '').strip()
        code = str(body.get('code') or '').strip()
        sid = str(body.get('session_id') or '')
        # 前端只传 session_id + code，手机号从会话里取
        if not phone and sid:
            with _RLOCK:
                _se0 = _RSESS.get(sid) or {}
            phone = str(_se0.get('phone') or '')
        if not code:
            h._send_json(fail('请输入验证码'))
            return True
        if not phone:
            h._send_json(fail('会话已过期，请返回上一步重新发送验证码'))
            return True
        try:
            r = manager.login(phone, code)
        except Exception as e:
            h._send_json(fail('登录异常: %s' % e))
            return True
        if not (isinstance(r, dict) and r.get('ok')):
            h._send_json(fail((r or {}).get('message') or '登录失败'))
            return True
        if not sid:
            sid = _rsess_new(phone)
        with _RLOCK:
            se = _RSESS.setdefault(sid, {'phone': phone, 'step': 1, 'data': {}, 'ts': 0})
            se['step'] = 2
            se['phone'] = phone
            se['data'].update({'login_ok': True})
            import time as _t
            se['ts'] = _t.time()
        rec = (r.get('record') if isinstance(r, dict) and isinstance(r.get('record'), dict) else None) or store.find_account(phone) or {}
        _vs_raw = rec.get('verifyStatus')
        try:
            _vs = int(_vs_raw) if _vs_raw is not None else None
        except Exception:
            _vs = None
        # 已实名 → 地址；明确未实名(0) → 实名；未知(None) → 不阻塞，直接地址
        _next = 'address' if (_vs is None or _vs == 1) else 'identity'
        h._send_json(ok({'session_id': sid, 'next_step': _next,
                         'register_time': rec.get('registerTime') or '',
                         'verify_status': _vs},
                        '登录成功'))
        return True
    # 直接登录（跳过验证码的快捷路径）
    if p == '/api/remote/direct_login' and method == 'POST':
        phone = str(body.get('phone') or '').strip()
        code = str(body.get('code') or '').strip()
        if not phone or not code:
            h._send_json(fail('手机号/验证码不能为空'))
            return True
        try:
            r = manager.login(phone, code)
            okc = isinstance(r, dict) and r.get('ok')
            sid = _rsess_new(phone) if okc else ''
            _rec = store.find_account(phone) or {}
            try:
                _vs2 = int(_rec.get('verifyStatus') or 0)
            except Exception:
                _vs2 = 0
            h._send_json(ok({'session_id': sid,
                             'need_verify': _vs2 != 1,
                             'need_address': _vs2 == 1,
                             'verify_status': _vs2}, '登录成功') if okc
                         else fail((r or {}).get('message') or '登录失败'))
        except Exception as e:
            h._send_json(fail('登录异常: %s' % e))
        return True
    # 3) 提交实名
    if p == '/api/remote/submit_identity' and method == 'POST':
        sid = str(body.get('session_id') or '')
        name = str(body.get('realName') or body.get('userName') or '').strip()
        idc = str(body.get('idCard') or body.get('idCode') or '').strip()
        with _RLOCK:
            se = _RSESS.get(sid)
        phone = (se or {}).get('phone') or str(body.get('phone') or '')
        if not phone:
            h._send_json(fail('会话不存在，请重新发码'))
            return True
        try:
            r = manager.submit_identity(phone, name, idc)
            okc = isinstance(r, dict) and (r.get('ok') or r.get('code') == 2000)
            if se is not None:
                with _RLOCK:
                    se['step'] = 4
                    se['data'].update({'identity': {'name': name, 'idCode': idc}})
            h._send_json(ok({'verify_status': 1, 'session_id': sid}, '实名提交成功') if okc
                         else fail((r or {}).get('message') or '实名提交失败'))
        except Exception as e:
            h._send_json(fail('实名异常: %s' % e))
        return True
    # 4) 提交地址
    if p == '/api/remote/submit_address' and method == 'POST':
        sid = str(body.get('session_id') or '')
        with _RLOCK:
            se = _RSESS.get(sid)
        phone = (se or {}).get('phone') or str(body.get('phone') or '')
        if not phone:
            h._send_json(fail('会话不存在，请重新发码'))
            return True
        addr = {
            'name': str(body.get('addrName') or body.get('name') or '').strip(),
            'mobile': str(body.get('addrPhone') or body.get('mobile') or phone),
            'provinceName': body.get('provinceName') or '',
            'provinceId': body.get('provinceId') or '',
            'cityName': body.get('cityName') or '',
            'cityId': body.get('cityId') or '',
            'districtName': body.get('districtName') or '',
            'districtId': body.get('districtId') or '',
            'townId': body.get('townId') or '',
            'townName': body.get('townName') or '',
            'buildingNumber': body.get('buildingNumber') or '',
            'address': body.get('address') or body.get('detailAddress') or '',
            'addressType': 1, 'isDefault': 1,
        }
        try:
            r = manager.upsert_address(phone, addr)
            okc = isinstance(r, dict) and (r.get('ok') or r.get('code') == 2000)
            if se is not None:
                with _RLOCK:
                    se['step'] = 5
                    se['data'].update({'address': addr})
            h._send_json(ok({'session_id': sid}, '地址已保存') if okc
                         else fail((r or {}).get('message') or '地址保存失败'))
        except Exception as e:
            h._send_json(fail('地址异常: %s' % e))
        return True
    if p == '/api/remote/skip_identity' and method == 'POST':
        sid = str(body.get('session_id') or '')
        with _RLOCK:
            if sid in _RSESS:
                _RSESS[sid]['step'] = 4
        h._send_json(ok({'session_id': sid}, '已跳过实名'))
        return True
    if p == '/api/remote/skip_address' and method == 'POST':
        sid = str(body.get('session_id') or '')
        with _RLOCK:
            if sid in _RSESS:
                _RSESS[sid]['step'] = 5
        h._send_json(ok({'session_id': sid}, '已跳过地址'))
        return True
    # 5) 查状态（前端传 session_id，也可能传 phone）
    if p == '/api/query_status' and method == 'POST':
        phone = str(body.get('phone') or body.get('mobile') or '').strip()
        sid = str(body.get('session_id') or '')
        if not phone and sid:
            with _RLOCK:
                _se = _RSESS.get(sid) or {}
            phone = str(_se.get('phone') or '')
        rec = store.find_account(phone) or {}
        # 顺便刷一次真实状态（实名/注册时间）
        try:
            if phone:
                manager.refresh(phone)
                rec = store.find_account(phone) or rec
        except Exception:
            pass
        h._send_json(ok({'phone': phone,
                         'register_time': rec.get('registerTime') or '',
                         'verify_status': rec.get('verifyStatus', 0),
                         'user_name': rec.get('userName') or ''},
                        '查询成功' if phone else '会话已过期，请重新添加'))
        return True
    # 电脑端：取待添加账号 / 确认接收
    if p == '/api/remote/pending' and method == 'GET':
        items = []
        with _RLOCK:
            for sid, se in list(_RSESS.items()):
                if se.get('step') >= 4:
                    items.append({'session_id': sid, 'phone': se.get('phone'),
                                  'step': se.get('step'), 'data': se.get('data')})
        h._send_json(ok({'items': items}))
        return True
    if p == '/api/remote/confirm' and method == 'POST':
        sid = str(body.get('session_id') or '')
        with _RLOCK:
            _RSESS.pop(sid, None)
        h._send_json(ok(None, 'ok'))
        return True
    # 授权机器码（本机无需授权）
    if p == '/api/remote/auth/machines' or p.startswith('/api/remote/auth/machines/'):
        if method == 'GET':
            h._send_json(ok({'machines': [], 'authorized': True}))
        else:
            h._send_json(ok(None, 'ok'))
        return True
    return False

def _imt_compat(h, method, p, body):
    """返回 True 表示已处理（iMT 特有接口）。"""
    # 回收站（恢复账号）
    if p == '/api/account_deleted/list' and method == 'GET':
        try:
            rows = store.load_deleted()
        except Exception:
            rows = []
        items = []
        for r in rows:
            rec = r.get('record') or {}
            items.append({
                'mobile': r.get('mobile'),
                'deletedAt': r.get('deletedAt'),
                'userName': rec.get('userName') or '',
                'verifyStatus': rec.get('verifyStatus', 0),
                'userId': rec.get('userId') or '',
                'registerTime': rec.get('registerTime') or '',
                'tokenAlive': rec.get('tokenAlive', True),
            })
        h._send_json(ok({'list': items, 'count': len(items)}))
        return True
    if p == '/api/account_deleted/restore' and method == 'POST':
        mobs = body.get('mobiles') or []
        okn = 0
        for _mb in mobs:
            try:
                if store.restore_deleted(str(_mb)):
                    okn += 1
            except Exception:
                pass
        h._send_json(ok({'restored': okn}, '已恢复 %d 个账号' % okn))
        return True
    if p == '/api/account_deleted/purge' and method == 'POST':
        mobs = body.get('mobiles') or []
        for _mb in mobs:
            try:
                store.purge_deleted(str(_mb))
            except Exception:
                pass
        h._send_json(ok(None, '已彻底删除 %d 个' % len(mobs)))
        return True
    # 远程添加账号（手机端 H5）
    if p.startswith('/api/remote/') or p == '/api/query_status':
        try:
            if _remote_handle(h, method, p, body):
                return True
        except Exception as _e:
            h._send_json(fail('远程接口异常: %s' % _e))
            return True
    # 刷新地址（只同步收货地址）
    if p == '/api/address_refresh_selected' and method == 'POST':
        mobs = body.get('mobiles') or []
        if not mobs:
            h._send_json(fail('请先勾选账号'))
            return True

        def _addr_one(_m):
            try:
                _sync_local_address(_m)
            except Exception:
                pass
        _imt_batch_run(mobs, _addr_one)
        h._send_json(ok(None, '已开始刷新地址（%d 个账号）' % len(mobs)))
        return True
    # 订单物流批量查询（iMT 6.7.0 新页面）
    if p.startswith('/api/order_logistics/'):
        try:
            if _ol_handle(h, method, p, body):
                return True
        except Exception as _e:
            h._send_json(fail('物流查询接口异常: %s' % _e))
            return True
    # ---- 用户系统（访问口令由部署层控制，这里恒为已登录）----
    if p == '/api/user/info':
        h._send_json(ok({'username': 'admin', 'role': 'admin', 'expire_at': 0,
                         'force_addr_auth': True}))
        return True
    if p == '/api/user/login':
        h._send_json(ok({'need_change_password': False}))
        return True
    if p == '/api/user/logout':
        h._send_json(ok(None, 'ok'))
        return True
    if p == '/api/user/change_password':
        h._send_json(fail('访问口令由服务器统一管理（环境变量 IMT_WEB_PASS）'))
        return True
    if p == '/api/user/remote_code':
        h._send_json(ok({'code': 'admin', 'username': 'admin'}))
        return True
    if p == '/api/user/remote_switch':
        if method == 'POST':
            h._send_json(ok({'enabled': True}, '已保存'))
        else:
            h._send_json(ok({'enabled': True}))
        return True
    if p == '/api/announcement':
        h._send_json(ok({'enabled': False, 'content': '', 'title': ''}))
        return True
    if p == '/api/maintenance':
        h._send_json(ok({'enabled': False}))
        return True
    # ---- 分组改名/排序（前端本地维护，后端幂等成功）----
    if p in ('/api/groups/rename', '/api/groups/sort'):
        h._send_json(ok(None, 'ok'))
        return True
    # ---- 备份/地址文件 ----
    if p == '/api/list_backups':
        bdir = os.path.join(store.DATA_DIR, 'imt_backups')
        items = []
        if os.path.isdir(bdir):
            for fn in sorted(os.listdir(bdir), reverse=True):
                if not fn.endswith('.zip'):
                    continue
                fp = os.path.join(bdir, fn)
                try:
                    _mtime = int(os.path.getmtime(fp))
                    _size = os.path.getsize(fp)
                except Exception:
                    _mtime, _size = 0, 0
                items.append({'name': fn, 'dir': 'imt_backups',
                              'time': _mtime, 'size': _size, 'path': fp})
        h._send_json(ok({'list': items, 'count': len(items)}))
        return True
    if p == '/api/restore_backup' and method == 'POST':
        _p = str(body.get('path') or body.get('name') or '')
        _name = os.path.basename(_p.replace('\\', '/'))
        if not _name:
            h._send_json(fail('缺少备份文件名'))
            return True
        try:
            _r = h._backup_restore(_name)
            if isinstance(_r, dict) and _r.get('ok'):
                try:
                    _rd_mgr.reload()
                except Exception:
                    pass
                h._send_json(_r)
            else:
                h._send_json(_r)
        except Exception as _e:
            h._send_json(fail('恢复失败: %s' % _e))
        return True
    if p == '/api/parse_address_file' and method == 'POST':
        try:
            r = _parse_addr_file(body)
            if r.get('ok'):
                h._send_json(ok({'text': r['text'], 'count': r['count']},
                                '解析成功 %d 条' % r['count']))
            else:
                h._send_json(fail(r.get('message') or '解析失败'))
        except Exception as e:
            h._send_json(fail('解析异常: %s' % e))
        return True
    # ---- 进度轮询 ----
    if p == '/api/refresh_status_progress':
        h._send_json(ok({'done': _IMT_PROGRESS['done'],
                         'total': _IMT_PROGRESS['total'],
                         'running': _IMT_PROGRESS['running']}))
        return True
    # ---- 批量刷新 ----
    if p == '/api/refresh_selected' and method == 'POST':
        mobs = body.get('mobiles') or []
        _imt_batch_run(mobs, lambda m: manager.refresh(m))
        h._send_json(ok(None, '已开始刷新 %d 个账号' % len(mobs)))
        return True
    # ---- 批量操作 ----
    if p == '/api/batch/delete' and method == 'POST':
        mobs = body.get('mobiles') or []
        _imt_batch_run(mobs, lambda m: store.delete_account(m))
        h._send_json(ok(None, '批量删除完成（%d 个）' % len(mobs)))
        return True
    if p == '/api/batch/logout' and method == 'POST':
        mobs = body.get('mobiles') or []
        _imt_batch_run(mobs, lambda m: manager.logout(m))
        h._send_json(ok(None, '批量注销完成（%d 个）' % len(mobs)))
        return True
    if p == '/api/batch/realname/submit' and method == 'POST':
        items = body.get('items') or []
        table = {str(x.get('mobile')): x for x in items if isinstance(x, dict)}

        def _do(m):
            it = table.get(m, {})
            manager.submit_identity(m, it.get('userName') or '', it.get('idCode') or '')
        _imt_batch_run([x.get('mobile') for x in items if isinstance(x, dict)], _do)
        h._send_json(ok(None, '批量实名提交完成（%d 个）' % len(items)))
        return True
    if p == '/api/batch/find-identity/submit' and method == 'POST':
        items = body.get('items') or []
        table = {str(x.get('mobile')): x for x in items if isinstance(x, dict)}

        def _do2(m):
            it = table.get(m, {})
            manager.submit_find_identity(m, it.get('userName') or '', it.get('idCode') or '')
        _imt_batch_run([x.get('mobile') for x in items if isinstance(x, dict)], _do2)
        h._send_json(ok(None, '批量找回身份完成（%d 个）' % len(items)))
        return True
    if p == '/api/batch/confirm_receipt' and method == 'POST':
        mobs = body.get('mobiles') or []

        def _confirm(m):
            try:
                r = manager.list_orders(m, 1, 20)
                data = r.get('data') or {}
                lst = data.get('orders') or data.get('list') or []
                for od in lst:
                    if not isinstance(od, dict):
                        continue
                    st = str(od.get('statusDesc') or '')
                    if ('待收货' in st) or ('待确认' in st) or ('已发货' in st):
                        manager.confirm_order(m, od.get('orderId'))
                        return
                if lst and isinstance(lst[0], dict):
                    manager.confirm_order(m, lst[0].get('orderId'))
            except Exception:
                pass
        _imt_batch_run(mobs, _confirm)
        h._send_json(ok(None, '批量确认收货已开始（%d 个）' % len(mobs)))
        return True
    # ---- 账号运维 ----
    if p == '/api/accounts/batch-clear-address' and method == 'POST':
        _mobs = body.get('mobiles') or []
        if not _mobs:
            h._send_json(fail('请先勾选要清空地址的账号'))
            return True

        def _clear_one(_m):
            try:
                _tok = _wap_token(_m)
                if not _tok:
                    return
                _st, _resp = H5.address_list(_tok)
                if _st == 200 and (_resp or {}).get('code') == 2000:
                    _lst = (_resp.get('data') or {}).get('list') or []
                    for _ad in _lst:
                        _aid = _ad.get('shipAddressId')
                        if _aid:
                            try:
                                H5.address_delete(_tok, _aid)
                            except Exception:
                                pass
            except Exception:
                pass
        _imt_batch_run(_mobs, _clear_one)
        h._send_json(ok(None, '已开始批量清空地址（%d 个账号）' % len(_mobs)))
        return True
    if p == '/api/accounts/force-address' and method == 'POST':
        _phones = body.get('phones') or []
        if isinstance(_phones, str):
            _phones = [x.strip() for x in _phones.replace('\r', '\n').split('\n') if x.strip()]
        if not _phones:
            h._send_json(fail('请填写要改地址的手机号'))
            return True
        _region = body.get('region') or {}
        # i茅台 区划 ID 需要 9 位（region4 里是 2/4/6/9 位短 ID，补 0 到 9 位）
        try:
            _region = dict(_region)
            for _k in ('provinceId', 'cityId', 'districtId', 'townId'):
                _v = str(_region.get(_k) or '').strip()
                if _v.isdigit() and len(_v) < 9:
                    _region[_k] = _v + '0' * (9 - len(_v))
        except Exception:
            pass
        _name = str(body.get('name') or '')
        _am = str(body.get('addrMobile') or '')
        _detail = str(body.get('address') or body.get('detail') or '')

        def _force_one(_m):
            _addr = {
                'name': _name or '收件人',
                'mobile': _am or _m,
                'provinceName': _region.get('provinceName') or '',
                'provinceId': _region.get('provinceId') or '',
                'cityName': _region.get('cityName') or '',
                'cityId': _region.get('cityId') or '',
                'districtName': _region.get('districtName') or '',
                'districtId': _region.get('districtId') or '',
                'townId': _region.get('townId') or '',
                'townName': _region.get('townName') or '',
                'address': _detail,
                'addressType': 1,
                'isDefault': 1,
            }
            _rec = store.find_account(_m)
            if not _rec:
                return {'mobile': _m, 'ok': False, 'msg': '账号不存在'}
            _errs = []
            # ① H5 域（需要 H5 会话；顶号/失效会失败）
            try:
                _tok = _wap_token(_m)
                if _tok:
                    _st, _resp = H5.address_upsert(_tok, _addr)
                    if _st == 200 and (_resp or {}).get('code') == 2000:
                        _sync_local_address(_m)
                        return {'mobile': _m, 'ok': True, 'msg': 'H5'}
                    _errs.append(str((_resp or {}).get('message') or ('HTTP %s' % _st))[:40])
                else:
                    _errs.append('无 H5 会话')
            except Exception as _e:
                _errs.append(str(_e)[:40])
            # ② App 域（顶号恢复后可用）
            try:
                from . import client as _cl
                _local = _cl.IMTLocal.from_account(_rec)
                _ar = _local.app_post('/xhr/front/user/address/ship/upsert',
                                      _addr, token=_rec.get('token') or '',
                                      signed=True)
                if isinstance(_ar, tuple):
                    _st2, _r2 = _ar[0], (_ar[1] if len(_ar) > 1 else {})
                else:
                    _st2, _r2 = 200, _ar
                _code2 = (_r2 or {}).get('code') if isinstance(_r2, dict) else None
                if _st2 == 200 and _code2 == 2000:
                    _sync_local_address(_m)
                    return {'mobile': _m, 'ok': True, 'msg': 'App'}
                _errs.append(str((_r2 or {}).get('message') or ('HTTP %s' % _st2))[:40])
            except Exception as _e:
                _errs.append('App:' + str(_e)[:36])
            return {'mobile': _m, 'ok': False, 'msg': ' / '.join(_errs)[:80]}
        _succ = 0
        _fail = 0
        _errs = []
        for _m in _phones:
            _r = _force_one(_m) or {}
            if _r.get('ok'):
                _succ += 1
            else:
                _fail += 1
                _errs.append('%s: %s' % (_m, _r.get('msg') or ''))
        _msg = '强改完成，成功 %d 个，失败 %d 个' % (_succ, _fail)
        if _errs:
            _msg += '（' + '；'.join(_errs[:3]) + '）'
        h._send_json(ok({'success': _succ, 'fail': _fail, 'errors': _errs}, _msg))
        return True
    if p == '/api/accounts/mark-cancelled' and method == 'POST':
        h._send_json(ok(None, 'ok'))
        return True
    # ---- 单号备注 / 自动代理 ----
    mm = re.match(r'^/api/account/(1\d{10})/remark$', p)
    if mm:
        h._send_json(ok(None, '备注已保存'))
        return True
    mm2 = re.match(r'^/api/account/(1\d{10})/set_proxy_auto$', p)
    if mm2:
        rec = store.find_account(mm2.group(1))
        if rec:
            rec['proxyUrl'] = '__pool__'
            store.upsert_account(rec)
        h._send_json(ok(None, '已切换为代理池自动分配'))
        return True
    return False


# ==================== iMT 账号字段补齐 ====================
def _imt_token_days_left(tok):
    try:
        p = str(tok).split('.')[1]
        p = p.replace('-', '+').replace('_', '/')
        while len(p) % 4:
            p += '='
        import base64 as _b64
        import json as _j
        pl = _j.loads(_b64.b64decode(p))
        exp = int(pl.get('exp') or 0)
        if not exp:
            return None
        import time as _t
        return max(0, int((exp * 1000 - _t.time() * 1000) / 86400000))
    except Exception:
        return None


def _imt_decorate_accounts(rows):
    """给 iMT 前端补它渲染需要的字段。"""
    out = []
    for a in rows:
        if not isinstance(a, dict):
            continue
        x = dict(a)
        d = _imt_token_days_left(x.get('token'))
        if d is not None:
            x['tokenDaysLeft'] = d
        x.setdefault('tokenAlive', True)
        x.setdefault('verifyStatus', 0)
        x.setdefault('kicked', False)
        x.setdefault('cancelled', False)
        if not x.get('group'):
            x['group'] = x.get('groupName') or '未分组'
        # 兜底：有 address 字符串但没 defaultAddress 时补一个（卡片显示用）
        if not x.get('defaultAddress') and not x.get('shippingAddress'):
            _ad = x.get('address')
            if isinstance(_ad, dict) and _ad.get('fullAddress'):
                x['defaultAddress'] = _ad
                x['shippingAddress'] = _ad
            elif isinstance(_ad, str) and _ad.strip():
                _o = {'name': '', 'mobile': '', 'fullAddress': _ad.strip(),
                      'dft': True, 'isDefault': True}
                x['defaultAddress'] = _o
                x['shippingAddress'] = _o
        addr = x.get('address')
        if isinstance(addr, dict):
            if not x.get('fullAddress'):
                parts = [addr.get('provinceName'), addr.get('cityName'),
                         addr.get('districtName'), addr.get('address')]
                x['fullAddress'] = ''.join([p for p in parts if p])
            if not x.get('idCardNo'):
                x['idCardNo'] = x.get('idCode') or ''
        elif not addr:
            x['address'] = None
        out.append(x)
    return out

def _make_xlsx_bytes(headers, rows):
    """纯标准库生成最小 xlsx。"""
    import base64 as _b64
    import io as _io
    import zipfile
    from xml.sax.saxutils import escape as _esc

    def _col(n):
        s = ''
        n += 1
        while n:
            n, r = divmod(n - 1, 26)
            s = chr(65 + r) + s
        return s

    sheet = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>']
    for ri, row in enumerate([headers] + rows, 1):
        sheet.append('<row r="%d">' % ri)
        for ci, v in enumerate(row):
            sheet.append('<c r="%s%d" t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>'
                         % (_col(ci), ri, _esc(str(v if v is not None else ''))))
        sheet.append('</row>')
    sheet.append('</sheetData></worksheet>')
    ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
          '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
          '</Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            '</Relationships>')
    wb = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
          'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
          '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>')
    wbrels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
              '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
              '</Relationships>')
    buf = _io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', ct)
        z.writestr('_rels/.rels', rels)
        z.writestr('xl/workbook.xml', wb)
        z.writestr('xl/_rels/workbook.xml.rels', wbrels)
        z.writestr('xl/worksheets/sheet1.xml', ''.join(sheet))
    return _b64.b64encode(buf.getvalue()).decode('ascii')



def _sync_local_address(mobile):
    """从平台重查地址列表，写回本地记录（defaultAddress/shippingAddress/address）。"""
    try:
        _tk = _wap_token(mobile)
        if not _tk:
            return
        _st, _resp = H5.address_list(_tk)
        if not (_st == 200 and (_resp or {}).get('code') == 2000):
            return
        _lst = (_resp.get('data') or {}).get('list') or []
        _rec = store.find_account(mobile)
        if not _rec:
            return
        if not _lst:
            _rec['defaultAddress'] = None
            _rec['shippingAddress'] = None
            _rec['address'] = ''
            store.upsert_account(_rec)
            return
        _a = _lst[0]
        for _x in _lst:
            if str(_x.get('dft')) in ('1', 'True', 'true') or _x.get('isDefault'):
                _a = _x
                break
        _full = ''.join([str(_a.get(k) or '') for k in
                         ('provinceName', 'cityName', 'districtName', 'address')]) \
            or str(_a.get('fullAddress') or '')
        _obj = {'name': _a.get('name') or '', 'mobile': _a.get('mobile') or '',
                'fullAddress': _full, 'dft': True, 'isDefault': True,
                'shipAddressId': _a.get('shipAddressId')}
        _rec['defaultAddress'] = _obj
        _rec['shippingAddress'] = _obj
        _rec['address'] = _full
        store.upsert_account(_rec)
    except Exception:
        pass



class Handler(BaseHTTPRequestHandler):
    server_version = 'IMT/1.0'
    protocol_version = 'HTTP/1.1'

    # ---------------- 访问密码 / 登录守卫 ----------------
    # 是否启用登录密码：由环境变量 IMT_AUTH 控制
    #   Windows 双击启动默认关闭（本机即用）
    #   Linux 启动脚本默认开启（服务器部署）
    AUTH_ENABLED = (os.environ.get('IMT_AUTH') or '0').strip().lower() in ('1', 'true', 'yes', 'on')
    AUTH_FREE_PAGES = ('/login.html', '/favicon.ico',
                       '/style.css', '/app.js', '/region4.js', '/region4.json', '/qrcode.js',
                       '/address_generator.html', '/user_guide.html')
    AUTH_FREE_PREFIX = ('/remote/', '/sf_query/', '/sf_check/', '/cs', '/mt-customer')
    AUTH_FREE_API = ('/api/auth/state', '/api/auth/setup',
                     '/api/user/login', '/api/user/logout',
                     '/api/query_status',
                     '/api/health', '/api/maintenance', '/api/announcement')
    AUTH_FREE_API_PREFIX = ('/api/remote/',)

    def _cookie_token(self):
        from . import auth as _auth
        return _auth.token_from_headers(self.headers)

    def _logged_in(self):
        from . import auth as _auth
        # 未设置过密码时一律视为未登录（避免残留会话导致 首页/登录页 互相跳转）
        if not _auth.is_initialized():
            return False
        return _auth.check_session(self._cookie_token())

    def _auth_state(self):
        from . import auth as _auth
        return {'initialized': _auth.is_initialized(),
                'logged_in': self._logged_in(),
                'username': _auth.get_username()}

    def _redirect(self, loc):
        self.send_response(302)
        self.send_header('Location', loc)
        self.send_header('Content-Length', '0')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()

    def _guard_page(self, p):
        """页面请求鉴权：未登录 → 跳登录页。返回 True 表示已响应。"""
        if not self.AUTH_ENABLED:
            return False
        if p in self.AUTH_FREE_PAGES or p.startswith(self.AUTH_FREE_PREFIX):
            return False
        if self._logged_in():
            return False
        self._redirect('/login.html')
        return True

    def _guard_api(self, p):
        """接口鉴权：未登录 → 401 NEED_LOGIN。返回 True 表示已响应。"""
        if not self.AUTH_ENABLED:
            return False
        if p in self.AUTH_FREE_API or p.startswith(self.AUTH_FREE_API_PREFIX):
            return False
        if p.startswith('/cs') or p.startswith('/mt-customer'):
            return False
        if self._logged_in():
            return False
        self._send_json({'ok': False, 'data': None, 'code': 'NEED_LOGIN',
                         'message': '请先登录'}, 401)
        return True

    def _send_json_cookie(self, obj, cookie):
        data = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Set-Cookie', cookie)
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def _auth_api(self, method, p, body):
        """密码/会话接口。返回 True 表示已响应。"""
        from . import auth as _auth
        if p == '/api/auth/state' and method == 'GET':
            self._send_json(ok(self._auth_state()))
            return True
        if p == '/api/auth/setup' and method == 'POST':
            pwd = str(body.get('password') or body.get('pwd') or '')
            okc, msg = _auth.setup_password(pwd)
            if not okc:
                self._send_json(fail(msg))
                return True
            token = _auth.create_session()
            self._send_json_cookie(
                ok({'initialized': True, 'logged_in': True,
                    'username': _auth.get_username()}, msg),
                _auth.session_cookie(token))
            return True
        if p == '/api/user/login' and method == 'POST':
            user = str(body.get('username') or _auth.get_username()).strip()
            pwd = str(body.get('password') or body.get('pwd') or '')
            if not _auth.is_initialized():
                # 首次使用：默认密码 123456，登录后强制改密
                if user == _auth.get_username() and pwd == '123456':
                    token = _auth.create_session(user)
                    self._send_json_cookie(
                        ok({'username': user, 'initialized': False,
                            'need_change_password': True}, '登录成功，请修改默认密码'),
                        _auth.session_cookie(token))
                else:
                    self._send_json(fail('首次登录请使用默认密码 123456'))
                return True
            if user != _auth.get_username() or not _auth.verify_password(pwd):
                self._send_json(fail('用户名或密码不正确'))
                return True
            token = _auth.create_session(user)
            self._send_json_cookie(
                ok({'username': user, 'initialized': True}, '登录成功'),
                _auth.session_cookie(token))
            return True
        if p == '/api/user/logout':
            _auth.revoke_session(self._cookie_token())
            self._send_json_cookie(ok(None, '已退出登录'), _auth.clear_cookie())
            return True
        if p == '/api/user/change_password' and method == 'POST':
            old = str(body.get('old_password') or body.get('oldPwd') or '')
            new = str(body.get('new_password') or body.get('newPwd') or '')
            if not _auth.is_initialized():
                # 首次改密：只认默认密码 123456
                if old != '123456':
                    self._send_json(fail('原密码不正确（首次登录默认密码为 123456）'))
                    return True
                if len(str(new or '')) < 6:
                    self._send_json(fail('新密码至少 6 位'))
                    return True
                okc, msg = _auth.setup_password(new)
                if okc:
                    token = _auth.create_session()
                    self._send_json_cookie(
                        ok({'need_relogin': False}, msg), _auth.session_cookie(token))
                else:
                    self._send_json(fail(msg))
                return True
            okc, msg = _auth.change_password(old, new)
            if okc:
                self._send_json_cookie(ok({'need_relogin': True}, msg), _auth.clear_cookie())
            else:
                self._send_json(fail(msg))
            return True
        if p == '/api/user/info':
            self._send_json(ok({'username': _auth.get_username(), 'role': 'admin',
                                'expire_at': 0, 'force_addr_auth': True}))
            return True
        return False

    # ---------------- 基础 ----------------
    def _send_json(self, obj, status=200):
        data = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def _send_static(self, path):
        if path in ('/', '/index.html'):
            path = '/index.html'
        rel = path.lstrip('/').replace('..', '_')
        full = os.path.join(WEB_DIR, rel)
        if not os.path.isfile(full):
            self._send_json(fail('404 not found'), 404)
            return
        ext = os.path.splitext(full)[1].lower()
        ctype = STATIC_TYPES.get(ext, 'application/octet-stream')
        with open(full, 'rb') as f:
            data = f.read()
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-cache')
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET,POST,PUT,DELETE,OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type,Authorization')
        self.end_headers()

    def do_GET(self):
        p = urllib.parse.urlparse(self.path).path
        if (p.startswith('/api/') or p in ('/api',)
                or p.startswith('/cs') or p.startswith('/mt-customer')):
            self._route('GET', p)
        else:
            if self._guard_page(p):
                return
            self._send_static(p)

    def do_POST(self):
        p = urllib.parse.urlparse(self.path).path
        self._route('POST', p)

    def do_DELETE(self):
        p = urllib.parse.urlparse(self.path).path
        self._route('DELETE', p)

    def do_PUT(self):
        p = urllib.parse.urlparse(self.path).path
        self._route('PUT', p)

    # ---------------- 路由 ----------------
    def _route(self, method, p):
        try:
            return self._route_inner(method, p)
        except Exception as _e:
            import traceback as _tb
            try:
                with open(os.path.join(store.DATA_DIR, 'route_error.log'), 'a',
                          encoding='utf-8') as _f:
                    _f.write('\n=== %s %s ===\n' % (method, p))
                    _f.write(_tb.format_exc())
            except Exception:
                pass
            return self._send_json(fail('路由异常: %s' % _e))

    def _route_inner(self, method, p):
        q = urllib.parse.urlparse(self.path).query
        params = dict(urllib.parse.parse_qsl(q))
        body = _body_dict(self) if method == 'POST' else {}

        # 访问密码：密码/会话接口 + 登录守卫（必须排在所有业务路由之前）
        try:
            if self._auth_api(method, p, body):
                return
            if self._guard_api(p):
                return
        except Exception:
            pass

        # 前端兼容接口
        try:
            if _imt_compat(self, method, p, body):
                return
        except Exception as _e:
            return self._send_json(fail('兼容接口异常: %s' % _e))

        # 在线客服反代（/cs/ /cs-fe/ /cs-res/ /mt-customer/*）
        if p.startswith('/cs') or p.startswith('/mt-customer'):
            return self._cs_handle()

        # 申请人工客服
        if p == '/api/customer/apply' and method == 'POST':
            from .imt_cs import CustomerServiceProxy, apply_human
            try:
                r = apply_human(CustomerServiceProxy(), body.get('mobile') or '')
                if isinstance(r, dict) and 'ok' in r:
                    return self._send_json(r)
                return self._send_json(ok(r))
            except Exception as e:
                return self._send_json(fail('申请失败: %s' % e))

        # 授权（无卡密，恒放行）
        if p == '/api/auth/status':
            return self._send_json(ok({'product': 'imt', 'authorized': True,
                                       'session_valid': True, 'machine_code': '',
                                       'machine_code_formatted': '', 'card_type': 'permanent',
                                       'days_left': 0, 'expire_at': ''}))
        if p == '/api/auth/ping':
            return self._send_json(ok('pong'))
        if p == '/api/health':
            return self._send_json(ok({'status': 'up'}))
        if p == '/api/announcement':
            return self._send_json(ok(''))

        # 账号列表 / 保存
        if p == '/api/accounts' and method == 'GET':
            return self._send_json(ok(_imt_decorate_accounts(manager.list_accounts())))
        if p == '/api/accounts' and method == 'POST':
            rec = body.get('record') or body
            if rec.get('mobile'):
                store.upsert_account(rec)
                return self._send_json(ok(rec))
            return self._send_json(fail('缺 mobile'))

        # 发码 / 登录
        if p == '/api/send_code':
            phone = body.get('phone') or ''
            if not phone:
                return self._send_json(fail('缺手机号'))
            proxy = _resolve_proxy(body.get('proxyUrl') or '')
            resp, _dev = manager.send_code(phone, proxy)
            code = resp.get('code') if isinstance(resp, dict) else None
            if code in (2000, '2000'):
                return self._send_json(ok({'code': 2000}, '验证码已发送'))
            return self._send_json(fail(resp.get('message') or 'HTTP error',
                                        code=resp.get('code')), remote=resp)
        if p == '/api/login':
            phone = body.get('phone') or ''
            vcode = body.get('code') or body.get('vCode') or ''
            if not phone or not vcode:
                return self._send_json(fail('缺手机号或验证码'))
            proxy = _resolve_proxy(body.get('proxyUrl') or '')
            resp = manager.login(phone, vcode, proxy)
            if resp.get('ok'):
                # 登录成功后立即刷一次用户信息，把真实的实名状态/注册时间写回
                try:
                    _r2 = manager.refresh(phone, proxy)
                    _d2 = (_r2 or {}).get('resp') if isinstance(_r2, dict) else None
                    _dd = None
                    if isinstance(_d2, dict):
                        _dd = _d2.get('data') or _d2
                    if not _dd and isinstance(_r2, dict):
                        _dd = _r2.get('data')
                    rec = store.find_account(phone)
                    if rec and isinstance(_dd, dict) and _dd:
                        for _k_src, _k_dst in (('verifyStatus', 'verifyStatus'),
                                               ('userName', 'userName'),
                                               ('registerTime', 'registerTime')):
                            if _dd.get(_k_src) is not None:
                                rec[_k_dst] = _dd[_k_src]
                        if _dd.get('idCode') and not rec.get('idCode'):
                            rec['idCode'] = _dd['idCode']
                        store.upsert_account(rec)
                        resp['record'] = rec
                except Exception:
                    pass
                return self._send_json(ok(resp.get('record')))
            return self._send_json(fail(resp.get('message') or '登录失败',
                                        code=resp.get('code')), remote=resp)

        # H5 绑定（订单前置）
        if p == '/api/send_code_h5':
            phone = body.get('phone') or ''
            st, r = H5.h5_send_code(phone)
            if st == 200 and (r.get('code') == 2000):
                return self._send_json(ok({'code': 2000}, '验证码已发送'))
            return self._send_json(fail(r.get('message') or 'HTTP error'), remote=r)
        if re.match(r'/api/account/[^/]+/bind_h5$', p) and method == 'POST':
            mobile = _m(self)
            st, r = H5.h5_login(mobile, body.get('code') or '')
            if r.get('ok') and r.get('wap_token'):
                rec = store.find_account(mobile) or {}
                rec['wap_token'] = r['wap_token']
                rec['wap_device_id'] = r.get('wap_device_id') or ''
                store.upsert_account(rec)
                return self._send_json(ok({'bound': True}))
            return self._send_json(fail(r.get('message') or 'H5 登录失败'), remote=r)

        # 账号详情 / 刷新 / 注销
        m = globals()['_m'](self)
        if m:
            if p == '/api/account/%s' % m and method == 'GET':
                rec = store.find_account(m)
                return self._send_json(ok(rec) if rec else self._send_json(fail('账号不存在')))
            if p == '/api/account/%s' % m and method == 'POST':
                # iMT 前端「添加/编辑账号」：保存账号记录（upsert）
                rec = body.get('record') or body
                if not isinstance(rec, dict) or not rec.get('mobile'):
                    return self._send_json(fail('缺少账号记录'))
                old = store.find_account(m) or {}
                merged = dict(old)
                merged.update(rec)
                merged['mobile'] = m
                store.upsert_account(merged)
                return self._send_json(ok(merged, '已保存'))
            if p == '/api/account/%s' % m and method == 'DELETE':
                # iMT「删除账号」：移到回收站（可在「恢复账号」里找回），不向平台注销
                if not store.find_account(m):
                    return self._send_json(fail('账号不存在'))
                try:
                    store.move_to_deleted(m)
                except Exception:
                    store.delete_account(m)
                return self._send_json(ok({'mobile': m}, '已移入回收站（可恢复）'))
            if p == '/api/account/%s/group' % m and method == 'POST':
                # iMT 卡片上的「分组」下拉框
                rec = store.find_account(m)
                if not rec:
                    return self._send_json(fail('账号不存在'))
                _g = str(body.get('group') or '').strip()
                rec['group'] = _g
                if _g:
                    rec['groupName'] = _g
                else:
                    rec.pop('groupName', None)
                store.upsert_account(rec)
                return self._send_json(ok({'mobile': m, 'group': _g}, '分组设置成功'))
            if p == '/api/account/%s/refresh' % m and method == 'POST':
                _r = manager.refresh(m, body.get('proxyUrl') or '')
                # iMT 前端读 r.data：把平台 resp.data 提升到 data（兼容两种前端）
                if isinstance(_r, dict) and 'data' not in _r and isinstance(_r.get('resp'), dict):
                    _r['data'] = _r['resp'].get('data') or _r['resp']
                try:
                    _sync_local_address(m)
                except Exception:
                    pass
                # 把平台真实数据写回本地记录（实名状态/姓名/注册时间）
                try:
                    _d = (_r or {}).get('data') if isinstance(_r, dict) else None
                    if isinstance(_d, dict) and _d:
                        _rec = store.find_account(m)
                        if _rec:
                            _changed = False
                            if _d.get('verifyStatus') is not None:
                                _v = int(_d.get('verifyStatus') or 0)
                                if _rec.get('verifyStatus') != _v:
                                    _rec['verifyStatus'] = _v
                                    _changed = True
                            if _d.get('userName'):
                                _un = str(_d['userName'])
                                if _rec.get('userName') != _un:
                                    _rec['userName'] = _un
                                    _changed = True
                            if _d.get('registerTime'):
                                _rt = str(_d['registerTime'])
                                if _rec.get('registerTime') != _rt:
                                    _rec['registerTime'] = _rt
                                    _changed = True
                            if _d.get('idCode') and not _rec.get('idCode'):
                                _rec['idCode'] = str(_d['idCode'])
                                _changed = True
                            if _changed:
                                store.upsert_account(_rec)
                except Exception:
                    pass
                return self._send_json(_r)
            if p == '/api/account/%s/proxy' % m and method == 'POST':
                rec = store.find_account(m)
                if not rec:
                    return self._send_json(fail('账号不存在'))
                rec['proxyUrl'] = body.get('proxyUrl') or ''
                store.upsert_account(rec)
                return self._send_json(ok({'mobile': m, 'proxyUrl': rec['proxyUrl']}))
            if p == '/api/account/%s/logout' % m and method == 'POST':
                return self._send_json(manager.logout(m))
            # 订单
            if p == '/api/account/%s/orders' % m and method == 'GET':
                guard = _h5_guard(m)
                if guard:
                    return self._send_json(guard)
                st, resp = H5.order_list(_wap_token(m),
                                         int(params.get('page') or 1),
                                         int(params.get('size') or 20))
                if st == 200 and (resp.get('code') == 2000):
                    _lst = [_imt_order_flat(o) for o in
                            ((resp.get('data') or {}).get('orderList') or [])]
                    return self._send_json(ok({'orders': _lst, 'list': _lst,
                                               'total': len(_lst),
                                               'hasMore': bool((resp.get('data') or {}).get('hasMore')),
                                               'raw': resp}))
                return self._send_json(fail(resp.get('message') or 'HTTP error'), remote=resp)
            mm = re.match(r'/api/account/%s/order/([^/]+)(/([a-z-]+))?' % re.escape(m), p)
            if mm:
                oid = mm.group(1)
                act = mm.group(3) or ''
                guard = _h5_guard(m)
                if guard:
                    return self._send_json(guard)
                if act == '' and method == 'GET':
                    st, resp = H5.order_detail(_wap_token(m), oid)
                elif act == 'logistics' and method == 'GET':
                    st, resp = H5.order_logistics(_wap_token(m), oid)
                elif act == 'receipt' and method == 'GET':
                    _rt = str(params.get('type') or '1')
                    _rec0 = store.find_account(m) or {}
                    _uid = str(_rec0.get('userId') or '')
                    try:
                        _st1, _d1 = H5.order_detail(_wap_token(m), oid)
                        if _st1 == 200 and isinstance(_d1.get('data'), dict) and _d1['data'].get('userId'):
                            _uid = str(_d1['data']['userId'])
                    except Exception:
                        pass
                    import time as _t3
                    _rp = ('/xhr/front/trade/order/receipt/query?__timestamp=%s&orderId=%s'
                           '&userId=%s&receiptType=%s'
                           % (int(_t3.time() * 1000), oid, _uid, _rt))
                    st, resp = H5.h5_request('GET', _rp, _wap_token(m))
                elif act == 'confirm' and method == 'POST':
                    st, resp = H5.order_confirm(_wap_token(m), oid)
                elif act == 'cancel' and method == 'POST':
                    _ost = body.get('orderStatus')
                    try:
                        _ost = int(_ost) if _ost not in (None, '') else 0
                    except Exception:
                        _ost = 0
                    if not _ost:
                        # 没传状态码：先从详情里取，避免平台 4030
                        try:
                            _st0, _d0 = H5.order_detail(_wap_token(m), oid)
                            if _st0 == 200 and isinstance(_d0.get('data'), dict):
                                _ost = int(_d0['data'].get('statusCode') or 0)
                        except Exception:
                            _ost = 0
                    st, resp = H5.order_cancel(_wap_token(m), oid,
                                               body.get('reason') or '', _ost)
                elif act == 'update' and method == 'POST':
                    # 平台 ops/update 要求完整订单数据（商品列表不能为空），先查详情再合并地址
                    _utok = _wap_token(m)
                    _full = {}
                    try:
                        _st0, _d0 = H5.order_detail(_utok, oid)
                        if _st0 == 200 and isinstance(_d0.get('data'), dict):
                            _full = _d0['data']
                    except Exception:
                        _full = {}
                    _payload = {
                        'orderId': _full.get('orderId') or oid,
                        'orderCartItemList': _full.get('orderCartItemList') or [],
                        'storeId': _full.get('storeId') or '',
                        'deliverMethod': _full.get('deliverMethod'),
                    }
                    # 地址字段（前端可能传 address/userAddressTO 或散字段）
                    _addr = {}
                    for _k in ('userAddressTO', 'address', 'shipAddress'):
                        _v = body.get(_k)
                        if isinstance(_v, dict) and _v:
                            _addr.update(_v)
                            break
                    for _k in ('name', 'mobile', 'provinceName', 'provinceId', 'cityName',
                               'cityId', 'districtName', 'districtId', 'townName', 'townId',
                               'address', 'detail', 'shipAddressId'):
                        if body.get(_k):
                            _addr[_k] = body[_k]
                    if _addr:
                        _old_ua = _full.get('userAddressTO') if isinstance(_full.get('userAddressTO'), dict) else {}
                        _merged = dict(_old_ua)
                        _merged.update(_addr)
                        _payload['userAddressTO'] = _merged
                        _payload['shipAddressId'] = _merged.get('shipAddressId') or 0
                    st, resp = H5.order_update(_utok, _payload)
                else:
                    return self._send_json(fail('未知订单操作'), 404)
                if act == 'receipt':
                    _rd = resp.get('data') if isinstance(resp.get('data'), dict) else {}
                    _dl = _rd.get('downloadUrl') or _rd.get('url') or ''
                    _pr = _rd.get('previewUrl') or _rd.get('url') or ''
                    if not (_dl or _pr):
                        return self._send_json(fail('平台未返回票据链接（可能未开票或未生成）',
                                                    remote=resp))
                    return self._send_json(ok({'url': _rd.get('url') or _dl,
                                               'downloadUrl': _dl, 'previewUrl': _pr,
                                               'actionCode': _rd.get('actionCode') or '',
                                               'raw': _rd}))
                if act == 'logistics':
                    # 物流：始终返回 {company,num,tel,steps[],note}，前端就不会卡「加载中」
                    _ld = resp.get('data') if isinstance(resp.get('data'), dict) else {}
                    _steps = []
                    for _s in (_ld.get('logisticsStepList') or _ld.get('steps')
                               or _ld.get('traces') or []):
                        if not isinstance(_s, dict):
                            continue
                        _steps.append({
                            'type': _s.get('stepType') or _s.get('status')
                                    or _s.get('type') or '物流',
                            'desc': _s.get('stepDesc') or _s.get('context')
                                    or _s.get('desc') or '',
                            'time': _s.get('operTime') or _s.get('time')
                                    or _s.get('date') or '',
                        })
                    _note = ''
                    _msg = str((resp or {}).get('message') or '')
                    if not _ld and not _steps:
                        if 'device id inconsistency' in _msg:
                            _note = '该账号 H5 会话设备不一致，请先在「订单」里发送 H5 验证码重新绑定'
                        elif 'invalid userId' in _msg or 'token expired' in _msg:
                            _note = '该账号登录已失效，请重新登录'
                        else:
                            _note = '暂无物流信息（自提订单无快递物流；快递订单可能尚未发货）'
                    return self._send_json(ok({
                        'company': (_ld.get('deliverCompany') or _ld.get('company')
                                    or _ld.get('expName') or ''),
                        'num': (_ld.get('deliverNum') or _ld.get('num')
                                or _ld.get('waybill') or _ld.get('mailNo') or ''),
                        'tel': (_ld.get('deliverCompanyTel') or _ld.get('tel')
                                or _ld.get('phone') or ''),
                        'steps': _steps,
                        'note': _note,
                        'raw': _ld,
                    }))
                if st == 200 and (resp.get('code') == 2000 or 'orderList' in str(resp)):
                    _d = resp.get('data') or resp
                    if act == '':
                        _d = _imt_order_detail_flat(_d)
                    return self._send_json(ok(_d))
                return self._send_json(fail(resp.get('message') or 'HTTP error'), remote=resp)
            if p == '/api/account/%s/cancel-reasons' % m and method == 'GET':
                guard = _h5_guard(m)
                if guard:
                    return self._send_json(guard)
                oid = params.get('orderId') or ''
                st, resp = H5.order_cancel_reasons(_wap_token(m), oid)
                if st == 200 and resp.get('code') == 2000:
                    _d = resp.get('data')
                    if isinstance(_d, dict) and isinstance(_d.get('data'), dict):
                        _inner = _d['data']
                        if _inner.get('reasons') is not None:
                            _d = _inner
                    _reasons = (_d or {}).get('reasons') if isinstance(_d, dict) else []
                    return self._send_json(ok({'reasons': _reasons or [], 'raw': resp}))
                return self._send_json(fail(resp.get('message') or 'HTTP error'), remote=resp)
            # 收货地址（H5 域）
            if p == '/api/account/%s/address' % m and method == 'GET':
                guard = _h5_guard(m)
                if guard:
                    return self._send_json(guard)
                st, resp = H5.address_list(_wap_token(m))
                if st == 200:
                    return self._send_json(ok(resp.get('data') or resp))
                return self._send_json(fail(resp.get('message') or 'HTTP error'), remote=resp)
            if p == '/api/account/%s/address' % m and method == 'POST':
                guard = _h5_guard(m)
                if guard:
                    return self._send_json(guard)
                st, resp = H5.address_upsert(_wap_token(m), body)
                if st == 200 and (resp or {}).get('code') == 2000:
                    _sync_local_address(m)
                return self._send_json(ok(resp.get('data') or resp) if st == 200
                                       else fail(resp.get('message') or 'HTTP error', remote=resp))
            if p == '/api/account/%s/address/delete' % m and method == 'POST':
                guard = _h5_guard(m)
                if guard:
                    return self._send_json(guard)
                st, resp = H5.address_delete(_wap_token(m), body.get('shipAddressId') or '')
                if st == 200 and (resp or {}).get('code') == 2000:
                    _sync_local_address(m)
                    return self._send_json(ok(resp.get('data') or resp, '地址已删除'))
                return self._send_json(fail(resp.get('message') or 'HTTP error', remote=resp))
            # 实名 / 找回身份（APP 域）
            if p == '/api/account/%s/realname-info' % m and method == 'GET':
                rec = store.find_account(m)
                if not rec:
                    return self._send_json(fail('账号不存在'))
                resp = H5.realname_info(manager._client_for_record(rec))
                return self._send_json(ok(resp.get('data') or resp))
            if p == '/api/account/%s/identity/submit' % m and method == 'POST':
                rec = store.find_account(m)
                if not rec:
                    return self._send_json(fail('账号不存在'))
                resp = H5.realname_submit(manager._client_for_record(rec),
                                          body.get('userName') or '', body.get('idCode') or '')
                code = resp.get('code') if isinstance(resp, dict) else None
                if code == 2000:
                    rec['verifyStatus'] = (resp.get('data') or {}).get('verifyStatus', 3)
                    store.upsert_account(rec)
                    return self._send_json(ok(resp.get('data') or {}))
                return self._send_json(fail(resp.get('message') or '实名提交失败', code=code),
                                       remote=resp)
            if p == '/api/account/%s/find-identity' % m and method == 'GET':
                rec = store.find_account(m)
                if not rec:
                    return self._send_json(fail('账号不存在'))
                resp = H5.find_identity_info(manager._client_for_record(rec))
                return self._send_json(ok(resp.get('data') or resp))
            if p == '/api/account/%s/find-identity/submit' % m and method == 'POST':
                rec = store.find_account(m)
                if not rec:
                    return self._send_json(fail('账号不存在'))
                resp = H5.find_identity_submit(manager._client_for_record(rec),
                                               body.get('userName') or '', body.get('idCode') or '')
                code = resp.get('code') if isinstance(resp, dict) else None
                if code == 2000:
                    return self._send_json(ok(resp.get('data') or {}))
                return self._send_json(fail(resp.get('message') or '找回失败', code=code),
                                       remote=resp)

        # 代理
        if p == '/api/proxy/config':
            if method == 'GET':
                return self._send_json(ok(store.load_proxy_config()))
            cfg = body.get('config') or body
            store.save_proxy_config(cfg)
            return self._send_json(ok(cfg))
        if p == '/api/proxy/fetch' and method == 'POST':
            _fr = proxy_pool.fetch_pool(body.get('config'))
            if isinstance(_fr, dict):
                _px = _fr.get('proxy') or ''
                _fr.setdefault('list', [_px] if _px else [])
                _fr.setdefault('count', len(_fr['list']))
                if not _fr.get('message'):
                    _fr['message'] = ('获取到代理: ' + _px) if _px else '提取失败（检查提取链接/白名单）'
            return self._send_json(_fr)
        if p == '/api/proxy/list' and method == 'GET':
            _pl = store.load_proxies()
            if not isinstance(_pl, list):
                _pl = []
            return self._send_json(ok({'list': _pl, 'count': len(_pl)}))
        if p == '/api/net/egress' and method == 'GET':
            px = _resolve_proxy(params.get('proxyUrl') or '')
            return self._send_json(ok({'ip': proxy_pool.egress_ip(px)}))
        if p == '/api/net/egress-note' and method == 'GET':
            return self._send_json(ok({}))
        if p == '/api/net/egress-test' and method == 'POST':
            px = _resolve_proxy(body.get('proxyUrl') or '')
            return self._send_json(ok({'ok': proxy_pool.tcp_check(px), 'ip': proxy_pool.egress_ip(px)}))

        # 导入 / 导出 / 分组
        if p == '/api/import' and method == 'POST':
            _txt = str(body.get('text') or '').strip()
            _grp = str(body.get('group') or '').strip()
            _res = manager.import_json_text(_txt)
            if not (_res or {}).get('ok'):
                # 账号串格式：@@@ 分隔账号，--- 分隔字段
                _res = self._import_account_strings(_txt)
            if (_res or {}).get('ok') and _grp:
                try:
                    for _a in store.load_accounts():
                        if _a.get('mobile') and not _a.get('group'):
                            pass
                except Exception:
                    pass
            return self._send_json(_res)
        if p == '/api/export' and method == 'GET':
          try:
            import time as _t4
            _fmt = str(params.get('fileFormat') or params.get('format') or 'csv').lower()
            _accs = store.load_accounts()
            # 勾选导出：phones=逗号分隔的手机号，只导出这些
            _ph = str(params.get('phones') or params.get('mobiles') or '').strip()
            if _ph:
                _sel = set(x.strip() for x in _ph.replace('，', ',').split(',') if x.strip())
                if _sel:
                    _accs = [a for a in _accs if str(a.get('mobile')) in _sel]
            if _fmt == 'xlsx':
                _hf = str(params.get('format') or 'simple').lower()
                _hdr = ['手机号', 'Token', 'Cookie']
                _rows = []
                for _a in _accs:
                    _mb = str(_a.get('mobile') or '')
                    if not _mb:
                        continue
                    _dh = _a.get('deviceHeaders') if isinstance(_a.get('deviceHeaders'), dict) else {}
                    if _hf == 'phoneonly':
                        _da = _a.get('defaultAddress') or _a.get('shippingAddress') or {}
                        _rows.append([_mb, _da.get('name') or '', _da.get('mobile') or '',
                                      _da.get('fullAddress') or _a.get('address') or ''])
                    elif _hf == 'full':
                        _rows.append([_mb, _a.get('userId') or '', _a.get('token') or '',
                                      _dh.get('mtDeviceId') or '', _a.get('cookie') or ''])
                    else:
                        _rows.append([_mb, _a.get('token') or '', _a.get('cookie') or ''])
                if _hf == 'phoneonly':
                    _hdr = ['手机号', '收货人', '收货手机', '收货地址']
                elif _hf == 'full':
                    _hdr = ['手机号', '用户ID', 'Token', '设备令牌', 'Cookie']
                return self._send_json(ok({'xlsx': _make_xlsx_bytes(_hdr, _rows),
                                           'count': len(_rows)}))
            if _fmt in ('json', 'external_json'):
                _doc = {'exportedAt': _t4.strftime('%Y-%m-%d %H:%M:%S'),
                        'count': len(_accs), 'accounts': _accs}
                return self._send_json(ok({'json': _doc, 'count': len(_accs)}))
            _lines = []
            for _a in _accs:
                _m = str(_a.get('mobile') or '')
                if not _m:
                    continue
                _dh = _a.get('deviceHeaders') if isinstance(_a.get('deviceHeaders'), dict) else {}
                if _fmt in ('full', 'traditional', 'format'):
                    # 传统文本格式（10 字段，兼容传图）
                    _lines.append('%s----%s----%s----%s----%s----%s----%s----%s----1----@@@' % (
                        _m, _a.get('userId') or '', _a.get('token') or '',
                        _dh.get('mtDeviceId') or _a.get('mt_device_id') or '',
                        _dh.get('simpleUserAgent') or '',
                        _dh.get('userAgent') or '',
                        _a.get('cookie') or '',
                        _dh.get('mtRs') or ''))
                elif _fmt == 'phoneonly':
                    _da = _a.get('defaultAddress') or _a.get('shippingAddress') or {}
                    _lines.append('%s----%s----%s----%s' % (
                        _m, _da.get('name') or '', _da.get('mobile') or '',
                        _da.get('fullAddress') or _a.get('address') or ''))
                else:
                    # simple / csv：手机号----token----cookie----@@@
                    _lines.append('%s----%s----%s----@@@' % (
                        _m, _a.get('token') or '', _a.get('cookie') or ''))
            _text = '\n'.join(_lines)
            return self._send_json(ok({'text': _text, 'count': len(_accs)}))
          except Exception as _ee:
            return self._send_json(fail('导出异常: %s' % _ee))
        if p == '/api/groups':
            _gl = store.load_groups()
            _groups = _gl.get('groups') if isinstance(_gl, dict) else []
            if not isinstance(_groups, list):
                _groups = []
            if method == 'GET':
                _accs = store.load_accounts()
                _ung = len([a for a in _accs
                            if not str(a.get('group') or a.get('groupName') or '').strip()])
                return self._send_json(ok({'groups': _groups, 'total': len(_accs),
                                           'ungrouped': _ung}))
            # POST：iMT 前端传 {name} 新建分组 / 或传 {groups:[...]} 整表覆盖
            if isinstance(body, dict) and body.get('groups') is not None:
                _groups = body['groups'] if isinstance(body['groups'], list) else _groups
            elif isinstance(body, dict) and body.get('name'):
                _name = str(body['name']).strip()
                _exists = any((isinstance(g, dict) and str(g.get('name')) == _name)
                              or (isinstance(g, str) and g == _name) for g in _groups)
                if _name and not _exists:
                    _groups.append({'name': _name, 'count': 0})
            store.save_groups({'groups': _groups})
            _accs = store.load_accounts()
            _ung = len([a for a in _accs
                        if not str(a.get('group') or a.get('groupName') or '').strip()])
            return self._send_json(ok({'groups': _groups, 'total': len(_accs),
                                       'ungrouped': _ung}))
        if p.startswith('/api/groups/') and method == 'DELETE':
            # 删除分组：从分组列表移除，组内账号移回未分组
            _name = urllib.parse.unquote(p[len('/api/groups/'):])
            _gl = store.load_groups()
            _groups = _gl.get('groups') if isinstance(_gl, dict) else []
            if not isinstance(_groups, list):
                _groups = []
            _groups = [g for g in _groups
                       if not ((isinstance(g, dict) and str(g.get('name')) == _name)
                               or (isinstance(g, str) and g == _name))]
            store.save_groups({'groups': _groups})
            for a in store.load_accounts():
                if str(a.get('group') or '') == _name:
                    a['group'] = ''
                    a.pop('groupName', None)
                    store.upsert_account(a)
            return self._send_json(ok({'groups': _groups}, '分组已删除'))

        # 批量绑定 H5 会话（订单/地址/客服的前置；H5 会话每账号独立）
        if p == '/api/accounts/bind-h5-batch' and method == 'POST':
            mobiles = body.get('mobiles') or []
            if not mobiles and body.get('confirmAll'):
                mobiles = [a.get('mobile') for a in store.load_accounts()]
            if not mobiles:
                return self._send_json(fail('请传 mobiles 列表（或 confirmAll=true 全量）'))
            sms_url = body.get('smsUrl') or ''
            results = []
            for m in mobiles:
                m = str(m)
                rec = store.find_account(m)
                if not rec:
                    results.append({'mobile': m, 'ok': False, 'message': '账号不存在'})
                    continue
                if rec.get('wap_token'):
                    results.append({'mobile': m, 'ok': True, 'message': '已有 H5 会话'})
                    continue
                st, r = H5.h5_send_code(m)
                if not (st == 200 and r.get('code') == 2000):
                    results.append({'mobile': m, 'ok': False,
                                    'message': 'H5 发码失败: %s' % (r.get('message') or r)})
                    continue
                code = ''
                if not code:
                    results.append({'mobile': m, 'ok': False, 'waiting': True,
                                    'message': '已发 H5 验证码，请用 bind_h5 提交'})
                    continue
                st2, lr = H5.h5_login(m, code)
                if lr.get('ok') and lr.get('wap_token'):
                    rec['wap_token'] = lr['wap_token']
                    rec['wap_device_id'] = lr.get('wap_device_id') or ''
                    store.upsert_account(rec)
                    results.append({'mobile': m, 'ok': True, 'message': 'H5 绑定成功'})
                else:
                    results.append({'mobile': m, 'ok': False,
                                    'message': 'H5 登录失败: %s' % (lr.get('message') or '')})
            return self._send_json(ok({'items': results,
                                       'ok': sum(1 for x in results if x['ok']),
                                       'total': len(results)}, '批量绑定完成'))
        # 批量添加地址
        if p == '/api/accounts/batch-address' and method == 'POST':
            region = body.get('region') or {}
            items = body.get('items') or []
            results = []
            for it in items:
                mobile = str(it.get('mobile') or '').strip()
                if not mobile or not _wap_token(mobile):
                    results.append({'mobile': mobile, 'ok': False, 'message': '无 H5 会话'})
                    continue
                addr = dict(region)
                addr.update({'name': it.get('name') or '',
                             'mobile': it.get('addrMobile') or it.get('mobile') or '',
                             'address': it.get('address') or ''})
                st, resp = H5.address_upsert(_wap_token(mobile), addr)
                good = st == 200 and resp.get('code') == 2000
                results.append({'mobile': mobile, 'ok': good,
                                'message': resp.get('message') or ''})
            return self._send_json(ok({'items': results}, '批量添加完成'))

        # 订单中心旁路（9991 同服务）
        if p == '/api/oc/health':
            return self._send_json(ok({'status': 'up'}))
        if p == '/api/oc/accounts' and method == 'GET':
            rows = [{'mobile': a.get('mobile'), 'token': a.get('token') or '',
                     'user_id': a.get('userId'), 'tokenAlive': a.get('tokenAlive', True),
                     'wap': bool(_wap_token(a.get('mobile') or ''))}
                    for a in manager.list_accounts()]
            return self._send_json(ok(rows))
        if p == '/api/oc/call' and method == 'POST':
            mobile = str(body.get('mobile') or '').strip()
            meth = body.get('method') or 'h5_order_get'
            path = body.get('path') or ''
            if not mobile or not path:
                return self._send_json(fail('缺 mobile/path'))
            wap = _wap_token(mobile)
            if not wap:
                return self._send_json(fail('无 H5 会话', remote={'code': 4011}))
            if meth in ('h5_order_get', 'h5_get'):
                st, resp = H5.h5_request('GET', path, wap, params=body.get('params'))
            elif meth in ('h5_order_post', 'h5_post'):
                st, resp = H5.h5_request('POST', path, wap, body=body.get('data') or {},
                                         params=body.get('params'))
            else:
                return self._send_json(fail('不支持的调用方法: %s' % meth))
            return self._send_json(ok({'code': resp.get('code'), 'data': resp.get('data') or resp,
                                       'raw': resp}))
        if p == '/api/px/status':
            rows = manager.list_accounts()
            pool_n = sum(1 for a in rows if (a.get('proxyUrl') or '') == '__pool__')
            return self._send_json(ok({'total': len(rows), 'pool': pool_n,
                                       'direct': len(rows) - pool_n, 'other': 0}))
        if p == '/api/px/bulk' and method == 'POST':
            mode = body.get('mode') or ''
            changed = 0
            for a in store.load_accounts():
                if mode == 'pool':
                    a['proxyUrl'] = '__pool__'
                elif mode == 'direct':
                    a['proxyUrl'] = ''
                else:
                    continue
                store.upsert_account(a)
                changed += 1
            return self._send_json(ok({'changed': changed}))
        if p == '/api/px/assign' and method == 'POST':
            scope = body.get('scope') or 'pool'
            items = []
            assigned = failed = 0
            for a in store.load_accounts():
                if scope == 'pool' and (a.get('proxyUrl') or '') != '__pool__':
                    continue
                px = proxy_pool.get_proxy(refresh=True)
                if not px:
                    items.append({'mobile': a.get('mobile'), 'ok': False, 'message': '代理池为空'})
                    failed += 1
                    continue
                a['pinProxyUrl'] = px
                a['pinProxyAt'] = int(time.time() * 1000)
                a['lastProxyIp'] = proxy_pool.egress_ip(px)
                store.upsert_account(a)
                items.append({'mobile': a.get('mobile'), 'ok': True,
                              'ip': a.get('lastProxyIp') or ''})
                assigned += 1
            return self._send_json(ok({'items': items, 'assigned': assigned, 'failed': failed},
                                      '分配完成'))
        # 发票（H5 域）
        if p == '/api/invoice/info' and method == 'POST':
            mobile = body.get('mobile') or ''
            guard = _h5_guard(mobile)
            if guard:
                return self._send_json(guard)
            st, resp = H5.invoice_info(_wap_token(mobile), body.get('orderId') or '')
            return self._send_json(ok(resp) if st == 200 else fail('HTTP error', remote=resp))
        if p == '/api/invoice/supply' and method == 'POST':
            mobile = body.get('mobile') or ''
            guard = _h5_guard(mobile)
            if guard:
                return self._send_json(guard)
            st, resp = H5.invoice_supply(_wap_token(mobile), body)
            return self._send_json(ok(resp) if st == 200 else fail('HTTP error', remote=resp))
        # iMT 6.7.0 发票重开：/api/order/invoice/update {mobile, orderId, title, taxNo, phone}
        if p == '/api/order/invoice/update' and method == 'POST':
            mobile = str(body.get('mobile') or '')
            guard = _h5_guard(mobile)
            if guard:
                return self._send_json(guard)
            payload = {
                'orderId': body.get('orderId') or '',
                'title': body.get('title') or '',
                'taxNumber': body.get('taxNo') or '',
                'mobile': body.get('phone') or '',
                'type': 1, 'titleType': 1,
            }
            st, resp = H5.invoice_supply(_wap_token(mobile), payload)
            okc = (st == 200 and resp.get('code') == 2000)
            return self._send_json(
                ok(resp.get('data') or resp, '重开提交成功') if okc
                else fail(resp.get('message') or '重开发票失败', remote=resp))

        # 备份
        if p == '/api/backup/create' and method == 'POST':
            return self._send_json(self._backup_create())
        if p == '/api/backup/list' and method == 'GET':
            return self._send_json(ok(self._backup_list()))
        if p == '/api/backup/delete' and method == 'POST':
            return self._send_json(self._backup_delete(body.get('name') or ''))
        if p == '/api/backup/restore' and method == 'POST':
            return self._send_json(self._backup_restore(body.get('name') or ''))
        if p == '/api/backup/download' and method == 'GET':
            return self._backup_download(params.get('name') or '')

        # 批量工具（本地操作）
        if p == '/api/accounts/check-kicked' and method == 'POST':
            for a in store.load_accounts():
                try:
                    manager.refresh(a.get('mobile'), '')
                except Exception:
                    pass
            return self._send_json(ok({'done': True}))
        if p == '/api/accounts/clean-expired' and method == 'POST':
            rows = [a for a in store.load_accounts() if a.get('tokenAlive', True) is not False]
            store.save_accounts(rows)
            return self._send_json(ok({'removed': len(store.load_accounts())}))
        if p == '/api/accounts/mark-cancelled' and method == 'POST':
            mobile = body.get('mobile') or ''
            rec = store.find_account(mobile)
            if rec:
                rec['cancelled'] = True
                rec['cancelledReason'] = body.get('reason') or '已注销'
                store.upsert_account(rec)
            return self._send_json(ok({'done': True}))

        # 未实现（第二批）：返回可读错误而不是 404
        return self._send_json(fail('该功能正在纯 Python 化中（第二阶段）'), 501)

    # ---------------- 客服反代 ----------------
    def _cs_handle(self):
        from .imt_cs import CustomerServiceProxy
        body = b''
        if self.command in ('POST', 'PUT'):
            ln = int(self.headers.get('Content-Length') or 0)
            if ln:
                body = self.rfile.read(ln)
        try:
            proxy = CustomerServiceProxy()
            status, headers, data = proxy.handle(
                self.command, self.path, dict(self.headers.items()), body)
        except Exception as e:
            return self._send_json(fail('客服服务异常: %s' % e), 502)
        data = data if isinstance(data, (bytes, bytearray)) else str(data).encode('utf-8')
        self.send_response(status or 200)
        if isinstance(headers, dict):
            for k, v in headers.items():
                if k.lower() == "set-cookie":
                    def _sv(one):
                        x = str(one or "").strip()
                        for _ in range(3):
                            if x.startswith("[") and x.endswith("]"):
                                x = x[1:-1].strip()
                            if x[:1] in ("\"", "'"):
                                x = x[1:]
                            if x[-1:] in ("\"", "'"):
                                x = x[:-1]
                            x = x.strip()
                        return x
                    if isinstance(v, (list, tuple)):
                        for one in v:
                            self.send_header("Set-Cookie", _sv(one))
                    else:
                        self.send_header("Set-Cookie", _sv(v))
                    continue
                if k.lower() not in ('content-length', 'transfer-encoding'):
                    self.send_header(k, v)
        elif isinstance(headers, (list, tuple)):
            for k, v in headers:
                if str(k).lower() not in ('content-length', 'transfer-encoding'):
                    self.send_header(k, v)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # ---------------- 账号串导入 ----------------
    def _import_account_strings(self, text):
        """账号串导入。@@@ 分隔账号，---(任意个横线) 分隔字段。
        自动识别：手机号 / userId / token / cookie / deviceId(clips_) /
        simpleUA(android;34;oneplus;oph2201) / UA(Mozilla...) / 分辨率(1440*3200)。
        兼容「传统文本格式」10 字段。
        """
        import random
        import re as _re
        import time as _time
        if not text:
            return fail('请粘贴账号串')
        chunks = [c.strip() for c in text.split('@@@') if c.strip()]
        if not chunks:
            chunks = [text]
        imported = []
        bad = []
        new_mobiles = []
        for ch in chunks:
            parts = [x.strip().strip('-') for x in ch.split('---')]
            parts = [x for x in parts if x]
            mobile = token = cookie = dev = s_ua = ua = rs = uid = ''
            rest = []
            for x in parts:
                if not mobile and len(x) == 11 and x.isdigit() and x.startswith('1'):
                    mobile = x
                    continue
                if not uid and x.isdigit() and 6 <= len(x) <= 12:
                    uid = x
                    continue
                if x.startswith('eyJ') and x.count('.') == 2:
                    if not token:
                        token = x
                    elif not cookie:
                        cookie = x
                    continue
                if x.startswith('clips_') and not dev:
                    dev = x
                    continue
                if not s_ua and x.count(';') >= 2 and 'android' in x.lower():
                    s_ua = x
                    continue
                if not ua and 'Mozilla/' in x:
                    ua = x
                    continue
                if not rs and _re.match(r'^\d+\*\d+$', x):
                    rs = x
                    continue
                rest.append(x)
            if not mobile or not token:
                bad.append(ch[:40])
                continue
            # 从 token 补 userId / deviceId
            try:
                p = token.split('.')[1]
                p = p.replace('-', '+').replace('_', '/')
                while len(p) % 4:
                    p += '='
                import base64 as _b64
                _pl = json.loads(_b64.b64decode(p))
                if not uid and _pl.get('userId'):
                    uid = str(_pl['userId'])
                if not dev and _pl.get('deviceId'):
                    dev = str(_pl['deviceId'])
            except Exception:
                pass
            # 设备画像（原有实现：随机分配 deviceInfo/mtInfo，UA 里的 device-id 提取 deviceIdPlain）
            _did_plain = ''
            _m = _re.search(r'device-id/([0-9a-f]{16,})', ua or '')
            if _m:
                _did_plain = _m.group(1)
            if not _did_plain:
                _did_plain = ''.join(random.choice('0123456789abcdef') for _ in range(32))
            if not ua:
                ua = ('Mozilla/5.0 (Linux; Android 14; OPH2201 Build/UP1A.231005.007; wv) '
                      'AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/123.0.6312.118 '
                      'Mobile Safari/537.36 moutaiapp/1.9.20 device-id/' + _did_plain)
            if not s_ua:
                s_ua = 'android;34;oneplus;oph2201'
            if not rs:
                rs = '1080*2400'
            rec = {
                'mobile': mobile, 'userId': uid, 'token': token,
                'cookie': cookie or token,
                'userName': '', 'verifyStatus': 0, 'tokenAlive': True,
                'kicked': False, 'cancelled': False, 'proxyUrl': '__pool__',
                'mt_device_id': dev, 'device_id_raw': dev,
                'deviceHeaders': {
                    'mtDeviceId': dev or '',
                    'bsDvid': '',
                    'mtR': 'clips_OlU6TmFRag5rCXwbNAQ/Tz1SKlN8THcecBp/HGhHdw==',
                    'mtSn': 'clips_ehwpSC0fLBggRnJAdxYgFiAYLxl9Si5PfEl/TC0afkw==',
                    'userAgent': ua,
                    'simpleUserAgent': s_ua,
                    'deviceIdPlain': _did_plain,
                    'deviceInfo': ''.join(random.choice('0123456789abcdef') for _ in range(32)),
                    'mtInfo': ''.join(random.choice('0123456789abcdef') for _ in range(32)),
                    'mtDtime': _time.strftime('%a %b %d %H:%M:%S GMT+08:00 %Y', _time.localtime()),
                    'mtRs': rs,
                },
            }
            store.upsert_account(rec)
            imported.append(mobile)
            new_mobiles.append(mobile)
        if not imported:
            return fail('账号串解析失败：每段需要包含 手机号 和 token'
                        '（支持 手机号---token---cookie 或传统格式 手机号----userId----token----设备ID----设备信息----UA----cookie----分辨率）')
        # 导入后后台补齐（refresh + 地址），补齐账号信息
        if new_mobiles:
            try:
                import threading as _th3

                def _fill():
                    _time.sleep(1.5)
                    for _mob in new_mobiles:
                        try:
                            manager.refresh(_mob)
                        except Exception:
                            pass
                        try:
                            _tok = _wap_token(_mob)
                            if _tok:
                                _ast, _aresp = H5.address_list(_tok)
                                if _ast == 200 and (_aresp or {}).get('code') == 2000:
                                    _al = (_aresp.get('data') or {}).get('list') or []
                                    if _al:
                                        _a = _al[0]
                                        for _x in _al:
                                            if str(_x.get('dft')) in ('1', 'True', 'true') or _x.get('isDefault'):
                                                _a = _x
                                                break
                                        _full = ''.join([str(_a.get(k) or '') for k in
                                                         ('provinceName', 'cityName',
                                                          'districtName', 'address')]) \
                                            or str(_a.get('fullAddress') or '')
                                        _addr_obj = {
                                            'name': _a.get('name') or '',
                                            'mobile': _a.get('mobile') or '',
                                            'fullAddress': _full,
                                            'dft': True, 'isDefault': True,
                                            'shipAddressId': _a.get('shipAddressId'),
                                        }
                                        _rec = store.find_account(_mob)
                                        if _rec:
                                            _rec['defaultAddress'] = _addr_obj
                                            _rec['shippingAddress'] = _addr_obj
                                            _rec['address'] = _full
                                            store.upsert_account(_rec)
                        except Exception:
                            pass

                _th3.Thread(target=_fill, daemon=True).start()
            except Exception:
                pass
        msg = '导入成功 %d 个' % len(imported)
        if bad:
            msg += '（跳过 %d 段：缺手机号或 token）' % len(bad)
        return ok({'imported': len(imported), 'mobiles': imported,
                   'skipped': len(bad)}, msg)

    # ---------------- 备份 ----------------
    def _backup_create(self):
        import zipfile
        bdir = os.path.join(store.DATA_DIR, 'imt_backups')
        os.makedirs(bdir, exist_ok=True)
        fn = 'imt_backup_%s.zip' % time.strftime('%Y%m%d_%H%M%S')
        out = os.path.join(bdir, fn)
        with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as zf:
            for name in ('accounts.json', 'groups.json', 'proxies.json',
                         'proxy_config.json', 'cancelled_accounts.json'):
                fp = os.path.join(store.DATA_DIR, name)
                if os.path.isfile(fp):
                    zf.write(fp, name)
        # 自动清理：只保留最近 20 个备份
        try:
            _all = sorted([x for x in os.listdir(bdir) if x.endswith('.zip')], reverse=True)
            for _old in _all[20:]:
                try:
                    os.remove(os.path.join(bdir, _old))
                except Exception:
                    pass
        except Exception:
            pass
        return ok({'name': fn, 'path': out})

    def _backup_list(self):
        bdir = os.path.join(store.DATA_DIR, 'imt_backups')
        if not os.path.isdir(bdir):
            return []
        return [{'name': fn, 'size': os.path.getsize(os.path.join(bdir, fn))}
                for fn in sorted(os.listdir(bdir), reverse=True) if fn.endswith('.zip')]

    def _backup_delete(self, name):
        bdir = os.path.join(store.DATA_DIR, 'imt_backups')
        fp = os.path.join(bdir, os.path.basename(name))
        if os.path.isfile(fp):
            os.remove(fp)
        return ok({'done': True})

    def _backup_restore(self, name):
        import zipfile
        bdir = os.path.join(store.DATA_DIR, 'imt_backups')
        fp = os.path.join(bdir, os.path.basename(name))
        if not os.path.isfile(fp):
            return fail('备份不存在')
        with zipfile.ZipFile(fp) as zf:
            for n in ('accounts.json', 'groups.json', 'proxies.json', 'proxy_config.json'):
                try:
                    with open(os.path.join(store.DATA_DIR, n), 'wb') as f:
                        f.write(zf.read(n))
                except KeyError:
                    pass
        return ok({'restored': name})

    def _backup_download(self, name):
        bdir = os.path.join(store.DATA_DIR, 'imt_backups')
        fp = os.path.join(bdir, os.path.basename(name))
        if not os.path.isfile(fp):
            return self._send_json(fail('备份不存在'), 404)
        with open(fp, 'rb') as f:
            data = f.read()
        self.send_response(200)
        self.send_header('Content-Type', 'application/zip')
        self.send_header('Content-Disposition', 'attachment; filename=%s' % os.path.basename(name))
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt, *args):   # 安静模式：不刷控制台
        pass


def run(port=None, host='127.0.0.1'):
    port = int(port or os.environ.get('IMT_PORT') or 8899)
    store.ensure_dir()
    _rsess_load()   # 载入远程会话（重启不丢）
    # 启动时自动备份一次（「查看备份/恢复账号」面板要有内容）
    try:
        import threading as _th2
        def _auto_backup():
            try:
                _h = object.__new__(Handler)
                _h._backup_create()
            except Exception:
                pass
        _th2.Timer(5.0, _auto_backup).start()
    except Exception:
        pass
    # 启动后后台补齐所有账号的收货地址（卡片显示用）
    try:
        import threading as _th3

        def _fill_all_addrs():
            import time as _t9
            _t9.sleep(8)
            try:
                for _a in store.load_accounts():
                    _mb = str(_a.get('mobile') or '')
                    if not _mb:
                        continue
                    if _a.get('defaultAddress') or _a.get('shippingAddress'):
                        continue
                    try:
                        _tk = _wap_token(_mb)
                        if not _tk:
                            continue
                        _ast, _aresp = H5.address_list(_tk)
                        if _ast == 200 and (_aresp or {}).get('code') == 2000:
                            _al = (_aresp.get('data') or {}).get('list') or []
                            if _al:
                                _ad = _al[0]
                                for _x in _al:
                                    if str(_x.get('dft')) in ('1', 'True', 'true') or _x.get('isDefault'):
                                        _ad = _x
                                        break
                                _full = ''.join([str(_ad.get(_k) or '') for _k in
                                                 ('provinceName', 'cityName',
                                                  'districtName', 'address')]) or str(_ad.get('fullAddress') or '')
                                _obj = {'name': _ad.get('name') or '', 'mobile': _ad.get('mobile') or '',
                                        'fullAddress': _full, 'dft': True, 'isDefault': True,
                                        'shipAddressId': _ad.get('shipAddressId')}
                                _a['defaultAddress'] = _obj
                                _a['shippingAddress'] = _obj
                                _a['address'] = _full
                                store.upsert_account(_a)
                    except Exception:
                        pass
                    _t9.sleep(0.6)
            except Exception:
                pass

        _th3.Thread(target=_fill_all_addrs, daemon=True).start()
    except Exception:
        pass
    try:
        pass
    except Exception:
        pass
    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    print('[imt] pure-python server running at http://%s:%d/' % (host, port))
    # 9991 旁路：订单中心/代理/备份（前端 OC_BASE 写死 127.0.0.1:9991）
    try:
        import threading as _th
        srv2 = ThreadingHTTPServer((host, 9991), Handler)
        srv2.daemon_threads = True
        _th.Thread(target=srv2.serve_forever, daemon=True).start()
        print('[imt] sidecar running at http://%s:9991/' % host)
    except Exception as e:
        print('[imt] 旁路 9991 启动失败(忽略):', e)
    srv.serve_forever()


if __name__ == '__main__':
    run()
