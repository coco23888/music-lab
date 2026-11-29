#!/usr/bin/env bash
# 把 /var/www/handpan 从「平铺静态 + http.server」换成「web/ + data/ + explib_server.py(Basic)」
set -euo pipefail
cd /var/www/handpan

# 1) 旧平铺静态文件留档（回滚用），songs/assets 收进 web/
mkdir -p /var/tmp/handpan-old-flat
mv -f ./*.js ./*.css ./*.html /var/tmp/handpan-old-flat/ 2>/dev/null || true
mv assets songs web/

# 2) 数据搬进 data/（不在 web 根下）
mv /var/tmp/handpan-data/explib-server.sqlite data/
mv /var/tmp/handpan-data/experimental data/
chmod a-w data/explib-server.sqlite

# 3) 换 unit：静态 → explib_server + Basic 认证
sudo install -m 644 /var/tmp/handpan-web.service /etc/systemd/system/handpan-web.service
sudo install -m 600 -o root -g root /var/tmp/handpan-auth.env /etc/handpan-auth.env
sudo systemctl daemon-reload
sudo systemctl restart handpan-web
sleep 2
systemctl is-active handpan-web
