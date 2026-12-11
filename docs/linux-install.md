# iMT 管理器 · Linux 版 v6.9

i茅台 多账号管理工具，纯 Python 标准库实现（无需 pip 安装任何依赖）。

## 环境要求

- Linux（Debian/Ubuntu / CentOS / Arch 均可）
- Python **3.8+**（系统自带即可）
- 可选：有图形界面时会自动用浏览器打开；纯命令行服务器版直接用浏览器访问地址

## 启动

```bash
chmod +x imt-启动.sh
./imt-启动.sh
```

输出类似：

```
使用 Python: Python 3.10.12
启动地址: http://127.0.0.1:8899/
(首次进入需设置访问密码，之后用 admin + 你的密码登录)
```

浏览器打开 `http://127.0.0.1:8899/`。

### 常用参数

```bash
# 换端口
IMT_PORT=9000 ./imt-启动.sh

# 允许局域网/公网访问（云服务器用这个）
IMT_HOST=0.0.0.0 ./imt-启动.sh

# 指定密码（跳过首次设置，直接可用）
IMT_AUTO_PASSWORD=你的密码 ./imt-启动.sh
```

## 登录

- **首次进入**：页面会让你设置访问密码（至少 6 位）→ 设置后自动进入系统
- **之后进入**：用户名 `admin` + 你设置的密码
- **忘记密码**：删除 `.imt/auth.json` 后重启，会重新进入首次设置

## 数据目录

程序目录下 `.imt/`（首次运行自动创建）：

| 文件 | 内容 |
|---|---|
| `accounts.json` | 账号数据（含 token / 设备指纹） |
| `groups.json` | 分组 |
| `auth.json` | 访问密码（sha256+salt，无明文） |
| `sessions.json` | 登录会话（30 天） |
| `proxy_config.json` | 代理池配置 |
| `imt_backups/` | 自动备份（保留最近 20 份） |

## 功能

- 账号：添加（发码登录）/ 批量导入 / 导出（简化·完整·原JSON·xlsx）/ 分组 / 备注 / 删除（回收站可恢复）
- 订单：列表 / 详情 / 物流（顺丰单号+轨迹）/ 取消 / 确认收货 / 发票
- 地址：查询 / 新增 / 编辑 / 删除 / 批量地址 / 地址生成器
- 实名：查询 / 提交 / 批量提交 / 找回身份
- 代理：动态 API 提取 / 轮询 / 按账号固定
- 运维：刷新状态 / 刷新地址 / 顶号检测 / 清理过期
- 数据：备份 / 恢复 / 回收站 / 远程添加账号（手机端五步流程）

## 防火墙（云服务器）

```bash
# ufw
sudo ufw allow 8899/tcp

# firewalld
sudo firewall-cmd --add-port=8899/tcp --permanent && sudo firewall-cmd --reload
```

> 安全提示：`IMT_HOST=0.0.0.0` 对外开放时**务必设置强密码**，本程序自带登录保护。

## 停止

`Ctrl + C`，或：

```bash
pkill -f "main.py"
```

## 目录结构

```
iMT管理器-Linux版/
├─ imt-启动.sh        启动脚本
├─ main.py            入口
├─ app/
│  ├─ kernel/         后端（http.server + i茅台协议层 + 代理池 + 授权）
│  └─ web/            前端（index/login/app.js/style.css/region4…）
└─ .imt/              数据（首次运行创建）
```

## 说明

- 「删除账号」只从管理器移除并可恢复；「注销账号」才是向平台真注销（不可逆）。
- 发码/登录/订单等平台请求建议配代理（机房 IP 容易被平台限流）。
- 首次建议先用 1 个号测试发码登录链路。
