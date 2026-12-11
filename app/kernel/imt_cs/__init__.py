# -*- coding: utf-8 -*-
"""
在线客服模块（本地反代 + 资源路径重写 + 登录态注入）
==============================================
把 i茅台 官方在线客服 H5 反向代理到本地，并注入账号登录态；附带「申请人工客服」接口。

    from imt_cs import CustomerServiceProxy, serve

    proxy = CustomerServiceProxy()          # 默认读 ~/.imaotai/accounts.json
    proxy.handle('GET', '/cs/im?mobile=13800000000', headers={})   # 纯函数调用
    # 或起独立服务：
    serve(proxy, port=18090)
"""
from .accounts import AccountStore
from .apply import apply_human
from .proxy import CustomerServiceProxy
from .server import make_handler, serve

__all__ = ['CustomerServiceProxy', 'AccountStore', 'apply_human', 'serve', 'make_handler']
__version__ = '1.0.0'
