#!/usr/bin/env bash
# 服务器端一键部署。在服务器上跑，不是本机。
#
# 前提：代码已经传到 /opt/attendance（用 deploy/upload.ps1 从 Windows 传）
# 用法：
#   sudo bash /opt/attendance/deploy/install.sh
#
# 幂等：可以重复跑，已经装过的步骤会跳过。

set -euo pipefail

CODE_DIR=${CODE_DIR:-/opt/attendance}
DATA_DIR=${DATA_DIR:-/var/lib/attendance}
RUN_USER=${RUN_USER:-attendance}
PORT=${PORT:-8000}

say() { printf '\n\033[36m▸ %s\033[0m\n' "$1"; }
die() { printf '\033[31m✗ %s\033[0m\n' "$1" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "要用 sudo 跑：sudo bash $0"
[ -f "$CODE_DIR/server/app.py" ] || die "$CODE_DIR 里没有代码，先传代码（deploy/upload.ps1）"

say "1/7 装系统依赖"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip libgl1 libglib2.0-0 curl sqlite3 >/dev/null
echo "   python3 $(python3 --version 2>&1 | awk '{print $2}')"

say "2/7 建运行用户与数据目录"
if ! id "$RUN_USER" >/dev/null 2>&1; then
    useradd -r -s /bin/bash -m "$RUN_USER"
    echo "   已创建用户 $RUN_USER"
else
    echo "   用户 $RUN_USER 已存在"
fi
mkdir -p "$DATA_DIR"
chown -R "$RUN_USER:$RUN_USER" "$DATA_DIR" "$CODE_DIR"

say "3/7 装 Python 依赖（约 1 分钟）"
cd "$CODE_DIR"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -U pip
.venv/bin/pip install -q -r requirements.txt
echo "   依赖就绪"

say "4/7 装 systemd 服务"
sed -e "s#/opt/attendance#$CODE_DIR#g" \
    -e "s#/var/lib/attendance#$DATA_DIR#g" \
    -e "s#User=attendance#User=$RUN_USER#" \
    -e "s#Group=attendance#Group=$RUN_USER#" \
    "$CODE_DIR/deploy/attendance.service" > /etc/systemd/system/attendance.service
systemctl daemon-reload
systemctl enable attendance >/dev/null 2>&1 || true
systemctl restart attendance
sleep 3
systemctl is-active --quiet attendance || {
    journalctl -u attendance -n 30 --no-pager
    die "服务没起来，看上面的日志"
}
echo "   服务已启动"

say "5/7 开端口"
if command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
    ufw allow "$PORT"/tcp >/dev/null
    echo "   ufw 已放行 $PORT"
else
    echo "   ufw 没启用，跳过（云控制台的安全组记得单独开）"
fi

say "6/7 自检"
code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/api/v1/records" || true)
[ "$code" = "200" ] || die "本机访问 /api/v1/records 返回 $code，服务有问题"
echo "   HTTP 200"
curl -s "http://127.0.0.1:$PORT/api/v1/records" | head -c 120; echo

say "7/7 完成，下面是接下来要做的"
IP=$(curl -s --max-time 3 ifconfig.me || echo "<公网IP>")
cat <<EOF

  本机：   http://127.0.0.1:$PORT/admin
  公网：   http://$IP:$PORT/admin      ← 手机用 4G 打开验一下
  日志：   sudo journalctl -u attendance -f
  重启：   sudo systemctl restart attendance

  还没做的两件：
  1) 云控制台的安全组要放行 $PORT（和 ufw 是两层，别只开一层）
  2) 要 HTTPS 就装 certbot（deploy/README.md 第六节）
     —— 固件已支持 https://，但没对真实服务器联调过

EOF
