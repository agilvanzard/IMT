#!/usr/bin/env bash
# iMT 管理器 Linux 启动器
# 用法: ./imt-启动.sh            默认 127.0.0.1:8899
#       IMT_HOST=0.0.0.0 ./imt-启动.sh   允许局域网访问
#       IMT_PORT=9000 ./imt-启动.sh      换端口
set -e
cd "$(dirname "$0")"

HOST="${IMT_HOST:-127.0.0.1}"
PORT="${IMT_PORT:-8899}"
LOG="启动日志.txt"
echo "[$(date '+%Y-%m-%d %H:%M:%S')] 启动器运行" >> "$LOG"

# 找 Python3（3.8+）
PY=""
for cand in python3 python; do
  if command -v "$cand" >/dev/null 2>&1; then
    if "$cand" -c 'import sys; sys.exit(0 if sys.version_info >= (3,8) else 1)' >/dev/null 2>&1; then
      PY="$cand"
      break
    fi
  fi
done

if [ -z "$PY" ]; then
  echo "未找到 Python 3.8+，请先安装："
  echo "  Debian/Ubuntu: sudo apt install python3"
  echo "  CentOS/RHEL:   sudo yum install python3"
  echo "  Arch:          sudo pacman -S python"
  exit 1
fi

echo "使用 Python: $($PY --version 2>&1)"
echo "启动地址: http://${HOST}:${PORT}/"
echo "(首次进入需设置访问密码，之后用 admin + 你的密码登录)"

# 端口占用检查
if command -v ss >/dev/null 2>&1 && ss -ltn 2>/dev/null | grep -q ":${PORT} "; then
  echo "警告: 端口 ${PORT} 已被占用，若打不开请换端口：IMT_PORT=9000 ./imt-启动.sh"
fi

# 后台等待服务就绪后自动打开浏览器（有图形界面时）
(
  for i in $(seq 1 40); do
    sleep 0.5
    if command -v curl >/dev/null 2>&1 && curl -s -o /dev/null "http://127.0.0.1:${PORT}/login.html"; then
      if command -v xdg-open >/dev/null 2>&1; then
        xdg-open "http://127.0.0.1:${PORT}/" >/dev/null 2>&1 || true
      fi
      break
    fi
  done
) &

IMT_HOST="$HOST" IMT_PORT="$PORT" exec "$PY" main.py
