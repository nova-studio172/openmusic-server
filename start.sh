#!/bin/sh
set -x
gen_config() {
  python3 /opt/vgas/scripts/build_clash.py --country JP,KR --tcp-only --out /tmp/vg.yaml && cat >> /tmp/vg.yaml <<'YAML'
listeners:
  - name: kr-in
    type: socks
    port: 7891
    listen: 127.0.0.1
    proxy: "自动切换-KR"
  - name: jp-in
    type: socks
    port: 7892
    listen: 127.0.0.1
    proxy: "自动切换-JP"
YAML
}
gen_config || echo "vpngate config generation failed"
if [ -f /tmp/vg.yaml ]; then
  /usr/local/bin/mihomo -d /tmp -f /tmp/vg.yaml &
  echo $! > /tmp/mihomo.pid
fi
( while true; do sleep 10800; if gen_config; then kill $(cat /tmp/mihomo.pid) 2>/dev/null; /usr/local/bin/mihomo -d /tmp -f /tmp/vg.yaml & echo $! > /tmp/mihomo.pid; fi; done ) &
node /opt/bgutil/server/build/main.js &
exec python3 app.py
