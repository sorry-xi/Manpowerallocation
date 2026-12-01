#!/usr/bin/env bash
export PATH="C:/Users/ADMIUN/.workbuddy-ai/binaries/node/versions/22.22.2-2:$PATH"
cd "C:/Users/ADMIUN/workbuddy-ai/人力分摊系统"
mkdir -p shots
rm -f shots/*.png

agent-browser open http://127.0.0.1:8080/login >/dev/null 2>&1
sleep 3
agent-browser click '[ref=e2]' >/dev/null 2>&1
sleep 5
path=$(agent-browser eval "location.pathname" 2>&1 | tail -1)
echo "after login path=$path"

for p in p02 p03 p04 p05 p06 p07 p08 p09 p10 p11 p12 p13 p14 p15 p16 p17 p18; do
    agent-browser eval "window.location.href='http://127.0.0.1:8080/p/$p'" >/dev/null 2>&1
    sleep 3
    actual=$(agent-browser eval "location.pathname" 2>&1 | tail -1)
    echo "page=$p actual=$actual"
    agent-browser screenshot --full "shots/$p.png" >/dev/null 2>&1
    echo "  -> shots/$p.png"
done

agent-browser close >/dev/null 2>&1 || true
ls -la shots/ | awk '{print $5, $9}' | tail -20
