# -*- coding: utf-8 -*-
"""
独立 HTTP 服务（纯标准库）
==========================
    python -m imt_cs.server --port 18090
    # 然后浏览器打开 http://127.0.0.1:18090/cs/im?mobile=你的手机号

也可以只 import 处理器挂到自己的框架（见 README 的 Flask/FastAPI 示例）。
"""
import argparse
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .proxy import CustomerServiceProxy


def make_handler(proxy):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.0'
        server_version = 'IMT-CS/1.0'

        def log_message(self, fmt, *args):
            pass

        def _handle(self, method):
            try:
                length = int(self.headers.get('Content-Length') or 0)
            except Exception:
                length = 0
            body = self.rfile.read(length) if length else b''
            try:
                status, headers, content = proxy.handle(
                    method, self.path, headers=dict(self.headers.items()), body=body)
            except Exception as e:
                status, headers, content = 500, {'Content-Type': 'text/plain; charset=utf-8'}, \
                    ('代理异常: %s' % e).encode('utf-8')
            self.send_response(status)
            for k, v in (headers or {}).items():
                if k.lower() == 'set-cookie':
                    def _sv(one):
                        x = str(one or '').strip()
                        for _ in range(3):
                            if x.startswith('[') and x.endswith(']'):
                                x = x[1:-1].strip()
                            if x[:1] in ('"', "'"):
                                x = x[1:]
                            if x[-1:] in ('"', "'"):
                                x = x[:-1]
                            x = x.strip()
                        return x
                    if isinstance(v, (list, tuple)):
                        for one in v:
                            self.send_header('Set-Cookie', _sv(one))
                    else:
                        self.send_header('Set-Cookie', _sv(v))
                    continue
                self.send_header(k, str(v))
            self.send_header('Content-Length', str(len(content or b'')))
            self.end_headers()
            if method != 'HEAD' and content:
                try:
                    self.wfile.write(content)
                except Exception:
                    pass

        def do_GET(self):
            self._handle('GET')

        def do_POST(self):
            self._handle('POST')

        def do_HEAD(self):
            self._handle('HEAD')

    return Handler


def serve(proxy=None, host='127.0.0.1', port=18090, log=print):
    proxy = proxy or CustomerServiceProxy(log=log)
    httpd = ThreadingHTTPServer((host, port), make_handler(proxy))
    log('[cs] 在线客服服务: http://%s:%d/cs/im?mobile=你的手机号' % (host, port))
    log('[cs] 健康检查: http://%s:%d/health' % (host, port))
    return httpd


def main():
    ap = argparse.ArgumentParser(description='i茅台 在线客服本地反代')
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=18090)
    ap.add_argument('--accounts', default='', help='accounts.json 路径（默认 %USERPROFILE%/.imaotai/accounts.json）')
    ap.add_argument('--app-dir', default='', help='外部签名模块目录（用于 H5 签名，可省）')
    ap.add_argument('--no-engine', action='store_true', help='不用签名模块签名（纯直连）')
    args = ap.parse_args()

    proxy = CustomerServiceProxy(accounts_path=args.accounts or None,
                                 app_dir=args.app_dir or None,
                                 prefer_engine=not args.no_engine)
    httpd = serve(proxy, args.host, args.port)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        httpd.shutdown()


if __name__ == '__main__':
    main()
