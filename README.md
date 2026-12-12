# iMT 管理器 · i茅台多账号管理工具

<p align="center">
  <img src="https://github.com/agilvanzard/IMT/blob/main/screenshots/01-main-windows.png?raw=true" width="820" alt="iMT 管理器主界面">
</p>

<p align="center">
  <img alt="version" src="https://img.shields.io/badge/version-6.5-blue">
  <img alt="python" src="https://img.shields.io/badge/python-3.8%2B-3776AB">
  <img alt="license" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="platform" src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux-lightgrey">
  <img alt="deps" src="https://img.shields.io/badge/dependencies-none-success">
</p>

<p align="center">
  <b>纯 Python 标准库实现</b> 的 i茅台 多账号管理工具 · 无任何第三方依赖 · 无编译产物 · 开箱即用
</p>

---

## 📖 项目简介

**iMT 管理器** 是一款面向 i茅台 平台的本地账号管理工具，提供账号登录、订单查询、收货地址、实名认证、代理池、数据备份等一站式能力。

设计目标：

- **零依赖**：只用 Python 3.8+ 标准库，`pip install` 一行都不用
- **本地优先**：所有数据保存在本机 `.imt/` 目录，不上传任何第三方服务器
- **双域协议**：APP 域与 H5 域请求均按平台规范实现，支持代理池隔离
- **跨平台**：Windows 双击即用（可内置便携 Python），Linux 一条命令启动
- **一套代码**：同一份源码，两个启动脚本分别适配 Windows / Linux

---

## 🖼️ 界面预览

### 首次启动 · 免责声明

<p align="center">
  <img src="https://github.com/agilvanzard/IMT/blob/main/screenshots/01-main-windows.png?raw=true" width="780" alt="首次启动免责声明">
  <br>
  <sub>首次打开需阅读并同意免责声明（保存在浏览器 localStorage，只需一次）</sub>
</p>

### 功能介绍页

<p align="center">
  <img src="https://github.com/agilvanzard/IMT/blob/main/screenshots/03-features.png?raw=true" width="780" alt="功能介绍页">
  <br>
  <sub>内置功能介绍页，离线可查所有模块用法</sub>
</p>

### Linux 部署 · 访问密码

<p align="center">
  <img src="https://github.com/agilvanzard/IMT/blob/main/screenshots/02-login-linux.png?raw=true" width="620" alt="首次设置访问密码">
  <br>
  <sub>Linux 启动脚本默认开启访问密码：首次设置，之后 admin + 密码登录</sub>
</p>

### 订单物流批量查询

<p align="center">
  <img src="https://github.com/agilvanzard/IMT/blob/main/screenshots/05-order-logistics.png?raw=true" width="780" alt="订单物流批量查询">
  <br>
  <sub>多账号批量查询物流，支持顺丰单号与完整轨迹</sub>
</p>

### 订单列表

<p align="center">
  <img src="https://github.com/agilvanzard/IMT/blob/main/screenshots/06-orders.png?raw=true" width="820" alt="订单列表">
  <br>
  <sub>多账号订单列表：订单号 / 下单时间 / 配送方式 / 商品 / 数量 / 金额 / 门店 / 状态，一键查看详情与操作（图中号码均为演示假数据）</sub>
</p>

### 订单详情

<p align="center">
  <img src="https://github.com/agilvanzard/IMT/blob/main/screenshots/07-order-detail.png?raw=true" width="640" alt="订单详情">
  <br>
  <sub>订单详情：商品 / 金额 / 收货信息 / 自提点 / 下单·支付·提货时间，支持电子发票、电子销售单、查看物流（图中姓名、手机号、地址、订单号、时间均为演示假数据）</sub>
</p>

### 远程添加账号（手机端）

<p align="center">
  <img src="https://github.com/agilvanzard/IMT/blob/main/screenshots/04-remote.png?raw=true" width="460" alt="远程添加账号">
  <br>
  <sub>电脑生成链接/二维码，手机打开即可五步添加账号，结果自动同步回电脑</sub>
</p>

---

## ✨ 功能特性

| 模块 | 能力 |
|---|---|
| **账号管理** | 验证码登录、批量导入（JSON / 简化格式 / 传统 10 字段格式）、导出（简化 / 完整 / 原 JSON / CSV / xlsx）、分组、备注、回收站 |
| **订单** | 订单列表 / 详情 / 物流轨迹 / 提货码 / 取消 / 确认收货 / 电子发票 |
| **收货地址** | 查询 / 新增 / 编辑 / 删除 / 批量地址 / 地址生成器 / 与平台同步 |
| **实名认证** | 实名查询 / 提交 / 批量提交 / 找回身份 |
| **代理池** | 动态 API 提取 / 轮询分配 / 按账号固定 / 连通性预检 |
| **批量操作** | 批量刷新状态、批量清空地址、批量改分组、批量删除、全选账号 |
| **运维** | 顶号检测、清理过期、状态筛选、数据备份（自动保留最近 20 份）、回收站恢复 |
| **远程添加** | 电脑出链接/二维码 → 手机五步添加 → 自动同步（1 小时有效） |
| **在线客服** | 本地反代 + 登录态注入，可跳官方页面 |

---

## 📦 下载

| 平台 | 文件 | 说明 |
|---|---|---|
| **Windows** | [imt-manager-windows-v6.5.zip](https://github.com/agilvanzard/IMT/releases/download/v6.5/imt-manager-windows-v6.5.zip)（20 MB） | 自带便携 Python，解压双击 imt-启动.cmd |
| **Linux** | [imt-manager-linux-v6.5.zip](https://github.com/agilvanzard/IMT/releases/download/v6.5/imt-manager-linux-v6.5.zip)（1.1 MB） | 需系统 Python 3.8+，./imt-启动.sh 启动 |

> 也可以直接访问 [Releases 页面](https://github.com/agilvanzard/IMT/releases) 查看所有版本。

---

## 🚀 快速开始

### Windows

```powershell
# 1. 解压 / clone 后进入目录
# 2. 双击 imt-启动.cmd
# 3. 浏览器自动打开 http://127.0.0.1:8899/
```

> 需要 Python 3.8+；若目录下有 `runtime\python.exe`（便携 Python）则优先使用它，无需安装 Python。

### Linux

```bash
# 1. 启动（首次会让你设置访问密码）
chmod +x imt-启动.sh
./imt-启动.sh

# 2. 云服务器对外访问
IMT_HOST=0.0.0.0 ./imt-启动.sh
```

环境要求：Python **3.8+**（系统自带即可）。

---

## ⚙️ 参数（环境变量）

| 变量 | 默认 | 说明 |
|---|---|---|
| `IMT_HOST` | `127.0.0.1` | 监听地址；对外访问填 `0.0.0.0` |
| `IMT_PORT` | `8899` | 监听端口 |
| `IMT_AUTH` | Windows `0` / Linux `1` | 是否启用访问密码（`1` 开启，首次设置后需登录） |
| `IMT_AUTO_PASSWORD` | 空 | 首次启动自动设置访问密码（免网页设置） |

```bash
# Linux：换端口 + 对外 + 指定密码
IMT_PORT=9000 IMT_HOST=0.0.0.0 IMT_AUTO_PASSWORD='你的强密码' ./imt-启动.sh
```

```bat
:: Windows：命令行启动
set IMT_AUTH=1
set IMT_PORT=8899
imt-启动.cmd
```

---

## 📂 目录结构

```
IMT/
├─ imt-启动.cmd        # Windows 启动器（GBK 编码）
├─ imt-启动.sh         # Linux 启动器（默认开启访问密码）
├─ main.py             # 程序入口
├─ runtime/            # 可选：便携 Python（自行放置，已在 .gitignore）
├─ app/
│  ├─ kernel/          # 后端
│  │  ├─ server.py        # HTTP 路由（http.server）
│  │  ├─ client.py        # 平台请求客户端（APP 域 + H5 域）
│  │  ├─ session.py       # H5 域接口封装
│  │  ├─ protocol.py      # 协议常量与签名
│  │  ├─ signer.py        # 请求签名器
│  │  ├─ device.py        # 设备画像
│  │  ├─ account_store.py # 账号存储
│  │  ├─ manager.py       # 账号业务逻辑
│  │  ├─ proxy_pool.py    # 代理池
│  │  ├─ auth.py          # 访问密码与会话
│  │  └─ imt_cs/          # 在线客服本地反代
│  └─ web/             # 前端（HTML / CSS / JS / 地区数据）
├─ docs/               # 部署文档（Windows / Linux）
├─ screenshots/        # 界面截图
└─ .imt/               # 数据目录（首次运行自动创建，已忽略）
```

---

## 🏗️ 技术架构

```mermaid
flowchart LR
    B[浏览器] -->|HTTP :8899| W[前端 app/web]
    W -->|/api/*| S[server.py 路由]
    S --> M[manager 业务层]
    M --> C[client 平台客户端]
    M --> H[session H5 接口]
    C -->|APP 域| P[i茅台 平台]
    H -->|H5 域| P
    C -->|可选代理| X[代理池]
    S --> D[(.imt 本地数据)]
```

- **前端**：原生 HTML/CSS/JS（无构建步骤，改完刷新即生效）
- **后端**：`http.server` 单进程多线程，`/api/*` 全部 JSON
- **协议层**：APP 域（设备指纹 + 签名头）与 H5 域（JWT 会话）双通道
- **数据**：纯 JSON 文件，可直接备份/迁移，无需数据库

---

## ❓ 常见问题

<details>
<summary><b>发码/登录频繁失败？</b></summary>

平台有频率限制，同一手机号间隔 1–2 分钟再试；机房 IP 容易被风控，建议在「代理池设置」配置代理。
</details>

<details>
<summary><b>提示「登录已过期 / token expired」？</b></summary>

该账号的 token 过期，重新发码登录一次即可恢复。
</details>

<details>
<summary><b>提示「已在其他设备登录（顶号）」？</b></summary>

该号在手机上登录过，APP 域会话被顶掉。H5 域（地址、订单查询等）通常仍可用；需要 APP 域操作时，在本工具重新登录把号顶回来。
</details>

<details>
<summary><b>删除了账号还能找回吗？</b></summary>

「删除账号」会移入回收站（左侧「恢复账号」），可随时恢复。只有「注销账号」是向平台申请注销，不可逆。
</details>

<details>
<summary><b>页面空白 / 样式错乱？</b></summary>

按 `Ctrl + F5` 强制刷新。前端更新后浏览器缓存可能是旧版。
</details>

<details>
<summary><b>远程添加链接手机打不开？</b></summary>

链接里的 `127.0.0.1` 只能本机访问。用 `IMT_HOST=0.0.0.0` 启动（或使用局域网 IP），手机与电脑连同一网络。
</details>

<details>
<summary><b>Linux 忘记访问密码？</b></summary>

```bash
rm .imt/auth.json && ./imt-启动.sh   # 重启后回到首次设置
```
</details>

---

## 🔐 安全与隐私

- 账号数据、访问密码**只保存在本机** `.imt/`，不上传任何服务器
- `auth.json` 中的密码以 **sha256 + 随机盐** 存储，不保存明文
- 程序只与 i茅台 官方域名通信（可叠加自己的代理）
- 建议定期使用「查看备份」做数据快照

---

## ⚠️ 免责声明

1. 本工具为个人开发的账号管理辅助工具，通过 i茅台 平台的公开接口实现账号管理功能，**非官方产品**。
2. 使用本工具产生的一切风险（包括但不限于账号安全、交易风险及由此引发的任何纠纷与损失）均由使用者自行承担。
3. 请勿利用本工具从事任何违反平台用户协议、法律法规的活动，违规后果自负。
4. 继续使用即代表已阅读并同意本声明。

---

## 📄 开源许可

本项目基于 [MIT License](LICENSE) 开源，欢迎 Issue / PR。

---

<p align="center"><sub>iMT 管理器 · 仅供个人学习与账号管理使用</sub></p>
