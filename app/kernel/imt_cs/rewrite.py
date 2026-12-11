# -*- coding: utf-8 -*-
"""
响应改写 + 注入脚本
===================
上游客服页面的 HTML/JS 里写死了 h5/fe/resource 三个域名的绝对地址，
本地反代必须把它们改写成 `/cs/`、`/cs-fe/`、`/cs-res/`，否则页面会直接去访问
外网域名（跨域 + 没有登录态）。

另外要注入一段脚本：
1. 写 Cookie：MT-Token-Wap / MT-Device-ID-Wap（让页面 JS 认为已登录）
2. 劫持 fetch / XMLHttpRequest：把绝对 URL 改回 /cs/，并给每个请求加 X-Mobile 头
3. 右上角加一个「人工客服」按钮，点了调本模块的 /api/customer/apply
"""
import json

from . import config

HOST_MAP = (
    (config.H5_HOST, config.LOCAL_CS),
    (config.FE_HOST, config.LOCAL_FE),
    (config.RES_HOST, config.LOCAL_RES),
)


def rewrite_text(text):
    """把上游绝对地址改写成本地前缀（HTML/JS/CSS/JSON 通用）

    按客服反代接口 的替换顺序：
      1) 引号包住的「裸域名」（"https://h5.moutai519.com.cn"）→ 空串
         （SPA 里有 origin 比较逻辑，留着会让它认为自己在官方域名下）
      2) 带路径的完整 URL → 本地前缀（/cs/、/cs-fe/、/cs-res/）
    """
    if not text:
        return text
    # 1) 裸域名（引号包裹）→ 空串
    for q in ('"', "'"):
        for h in (config.H5_HOST, 'http://h5.moutai519.com.cn',
                  'https://fe.moutai519.com.cn', 'http://fe.moutai519.com.cn',
                  'https://resource.moutai519.com.cn', 'http://resource.moutai519.com.cn'):
            text = text.replace(q + h + q, q + q)
    # 2) 带路径的绝对地址 → 本地前缀
    for host, local in HOST_MAP:
        bare = host.split('://', 1)[1]
        text = text.replace(host + '/', local)
        text = text.replace('http://' + bare + '/', local)
        text = text.replace('//' + bare + '/', local)
    # 3) 内核里还专门修了一个 wasm 路径的混淆写法
    text = text.replace('"../mt-resource/static-union/', '"/cs-res/mt-resource/static-union/')
    return text


def is_text(content_type):
    ct = (content_type or '').lower()
    return any(h in ct for h in config.TEXT_MIME_HINTS)


def _inject_points(html):
    """找到注入点：<head> 之后、</body> 之前"""
    low = html.lower()
    head = low.find('<head')
    head_end = low.find('>', head) + 1 if head >= 0 else -1
    body_end = low.rfind('</body>')
    return head_end, body_end


def inject(html, mobile):
    """给客服首页注入 <base> 和工具脚本"""
    if not html:
        return html
    base_tag = '<base href="/cs/">'
    if '<base' not in html.lower():
        head_end, _ = _inject_points(html)
        if head_end > 0:
            html = html[:head_end] + base_tag + html[head_end:]
        else:
            html = base_tag + html
    script = '<script>%s</script>' % build_inject_js(mobile)
    body_end = html.lower().rfind('</body>')
    if body_end > 0:
        html = html[:body_end] + script + html[body_end:]
    else:
        html = html + script
    return html


def build_inject_js(mobile):
    """注入脚本（Cookie + fetch/XHR 改写 + 人工客服按钮）"""
    m = json.dumps(str(mobile or ''))
    return r'''
(function () {
  var MOBILE = %s;
  try {
    document.cookie = "YX_SUPPORT_WEBP=1; path=/";
  } catch (e) {}

  // 把 h5/fe/resource 的绝对地址改回本地反代前缀
  function rewriteUrl(url) {
    if (typeof url !== 'string') return url;
    var map = [
      ['https://h5.moutai519.com.cn/', '/cs/'],
      ['http://h5.moutai519.com.cn/', '/cs/'],
      ['//h5.moutai519.com.cn/', '/cs/'],
      ['https://fe.moutai519.com.cn/', '/cs-fe/'],
      ['http://fe.moutai519.com.cn/', '/cs-fe/'],
      ['//fe.moutai519.com.cn/', '/cs-fe/'],
      ['https://resource.moutai519.com.cn/', '/cs-res/'],
      ['http://resource.moutai519.com.cn/', '/cs-res/'],
      ['//resource.moutai519.com.cn/', '/cs-res/']
    ];
    for (var i = 0; i < map.length; i++) {
      if (url.indexOf(map[i][0]) === 0) return map[i][1] + url.substring(map[i][0].length);
    }
    return url;
  }

  // 劫持 fetch
  var origFetch = window.fetch;
  function patchedFetch(url, options) {
    url = rewriteUrl(url);
    options = options || {};
    options.credentials = 'include';
    var h = options.headers || {};
    try {
      if (h instanceof Headers) { h.set('X-Mobile', MOBILE); options.headers = h; }
      else { h['X-Mobile'] = MOBILE; options.headers = h; }
    } catch (e) {}
    return origFetch.call(this, url, options);
  }
  try { Object.defineProperty(window, 'fetch', { value: patchedFetch, writable: false, configurable: false }); }
  catch (e) { window.fetch = patchedFetch; }

  // 劫持 XMLHttpRequest
  var OrigXHR = window.XMLHttpRequest;
  function PatchedXHR() {
    var xhr = new OrigXHR(), origOpen = xhr.open, origSend = xhr.send, origSet = xhr.setRequestHeader;
    xhr.open = function (method, url) { url = rewriteUrl(url); this.__mSet = false; return origOpen.call(this, method, url); };
    xhr.setRequestHeader = function (n, v) { if (String(n).toLowerCase() === 'x-mobile') this.__mSet = true; return origSet.call(this, n, v); };
    xhr.send = function (body) {
      if (!this.__mSet) { try { origSet.call(this, 'X-Mobile', MOBILE); } catch (e) {} }
      return origSend.call(this, body);
    };
    return xhr;
  }
  PatchedXHR.prototype = OrigXHR.prototype;
  try { Object.defineProperty(window, 'XMLHttpRequest', { value: PatchedXHR, writable: false, configurable: false }); }
  catch (e) { window.XMLHttpRequest = PatchedXHR; }

  // 右上角「人工客服」按钮
  window.FH_MOBILE = MOBILE;
  function tip(msg, keep) {
    var d = document.getElementById('__fh_customer_tip');
    if (!d) {
      d = document.createElement('div');
      d.id = '__fh_customer_tip';
      document.body.appendChild(d);
    }
    d.textContent = msg;
    d.style.cssText = 'position:fixed;z-index:2147483647;left:50%%;top:58px;transform:translateX(-50%%);' +
      'max-width:460px;background:rgba(0,0,0,.86);color:#fff;border-radius:8px;padding:10px 13px;' +
      'font-size:16px;line-height:1.45;text-align:center;white-space:pre-wrap;';
    clearTimeout(window.__fh_tip_t);
    if (!keep) window.__fh_tip_t = setTimeout(function () { try { d.remove(); } catch (e) {} }, 8000);
  }
  function applyHuman() {
    if (window.__fh_busy) { tip('正在申请人工客服，请不要重复点击', true); return; }
    window.__fh_busy = 1;
    tip('正在申请人工客服...', true);
    fetch('/api/customer/apply', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mobile: MOBILE })
    }).then(function (r) { return r.json(); }).then(function (j) {
      window.__fh_busy = 0;
      if (j && j.ok) { tip('申请成功，请关闭对话窗口后重新打开', false); }
      else { tip('人工客服申请失败\n' + ((j && (j.message || j.error)) || '未知错误'), true); }
    }).catch(function (e) {
      window.__fh_busy = 0;
      tip('人工客服申请异常: ' + String(e && e.message || e), true);
    });
  }
  function addBtn() {
    try {
      if (!document.body) return;
      var b = document.getElementById('__fh_human_service_btn');
      if (!b) {
        b = document.createElement('button');
        b.id = '__fh_human_service_btn';
        b.type = 'button';
        b.innerHTML = '<span style="font-size:27px;line-height:1">&#127911;</span>';
        b.onclick = function (e) { e.preventDefault(); e.stopPropagation(); applyHuman(); return false; };
        document.body.appendChild(b);
      }
      b.title = '人工客服';
      b.style.cssText = 'position:fixed;z-index:2147483647;right:18px;top:28px;width:52px;height:52px;' +
        'border:2px solid #fff;border-radius:50%%;background:#CF2D26;color:#fff;font-size:24px;font-weight:900;' +
        'cursor:pointer;box-shadow:0 2px 10px rgba(0,0,0,.30);pointer-events:auto;display:flex;' +
        'align-items:center;justify-content:center;';
    } catch (e) {}
  }
  addBtn();
  if (!window.__fh_btn_timer) window.__fh_btn_timer = setInterval(addBtn, 1500);
})();
''' % m
