#!/data/data/com.termux/files/usr/bin/bash
# 태블릿에서 모의 계획 5분 점검을 켠다. 다시 돌려도 안전하다. 사용: cd ~/stock && git pull --ff-only && bash autotrader/termux/setup-plans.sh
# 점검(모의 계좌 조회·킬·위험 관문·자료·다른 프로필)이 하나라도 걸리면 주문을 켜지 않고 이유를 말한 뒤 끝난다. 실계좌는 다루지 않는다.
# 되돌리기: autotrader/profiles/plans.json 의 "auto" 를 "dry" 로(다음 점검부터 주문 없음). 당장 멈추기: python -m autotrader --config autotrader/autotrader.local.json kill-all
set -eu
export TZ=Asia/Seoul
cd "$HOME/stock"
CFG=autotrader/autotrader.local.json
git sparse-checkout add '/data/backfill/universe/a1a/*.jsonl' 2>/dev/null || true      # 종목 이름
. autotrader/termux/repo-data.sh
echo "1) 자료 받기(지수·일봉, 처음 한 번은 몇 분)"
DL_MAX=300 fetch_repo_data
echo "2) 모의 프로필"
mkdir -p autotrader/profiles logs
for p in plans rule-pbr; do [ -f "autotrader/profiles/$p.json" ] || cp "autotrader/profiles.example/$p.json" "autotrader/profiles/$p.json"; done      # 규칙은 꺼진 채로 — 폰 '규칙' 탭에서 켠다
echo "3) 모의 계좌 조회(주문 없음)"
python -m autotrader --config "$CFG" --profile plans snapshot || true
python -m autotrader --config "$CFG" --profile rule-pbr snapshot || true
echo "4) 켜기 전 점검"
if ! python -m autotrader.plans_ready "$CFG" --enable; then
  echo "주문을 켜지 않았다. 위 이유를 고친 뒤 같은 명령을 다시 돌린다."
  exit 1
fi
echo "5) 반복 실행을 모의 주문 켜짐으로 다시 시작"
B="$HOME/.termux/boot/start-loop.sh"
if [ -f "$B" ]; then      # 재부팅 뒤에도 같은 상태로 뜨게(원본은 .bak)
  cp "$B" "$B.bak"
  sed -i -E '/--execute/!s#(bash +[^ ]*run-loop\.sh"?)#\1 --execute#' "$B"
  grep -n 'run-loop.sh.* --execute' "$B" || echo "주의: 자동 시작 파일을 못 고쳤다 — 재부팅하면 주문 꺼짐으로 뜬다"
else
  echo "주의: 자동 시작 파일이 없다 — 재부팅하면 다시 켜야 한다"
fi
pkill -f 'run-loop\.sh' || true
pkill -f 'autotrader.* serve' || true      # 화면도 새 코드로 — 반복 실행이 다시 띄운다
sleep 1
nohup bash autotrader/termux/run-loop.sh --execute > /dev/null 2>&1 &
sleep 20
pgrep -af 'run-loop\.sh' || { echo "반복 실행이 안 떴다"; exit 1; }
tail -n 3 logs/autotrader.log 2>/dev/null || true
if [ ! -f autotrader/state/web_auth.json ]; then
  echo "남은 것: 계획을 적을 화면의 비밀번호 만들기 → python -m autotrader --config $CFG web-setup"
fi
grep "tailnet — " logs/web.log 2>/dev/null | tail -n 1 | sed "s/tailnet — /폰에서 열 주소(폰·태블릿 둘 다 Tailscale 켠 상태): /" || true
echo "폰에서(VPN 없이, 등록한 지문으로): https://stock-alerts.wonithink.workers.dev/app"
echo "이 태블릿에서 열 주소: http://127.0.0.1:8787/ → 로그인 → 매매 계획 (로그인 전에는 다른 주소가 전부 404)"
