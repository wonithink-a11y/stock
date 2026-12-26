# run-loop.sh · setup-plans.sh 가 source 한다. 계획 점검이 쓰는 공개 자료 세 개(지수·일봉·PBR 규칙의 이달 종목표)를 받아 둔다 — 키 없음, 바뀐 때만 내려받는다.
# 저장소 폴더가 아니라 state 아래에 둔다: 부분 체크아웃 폴더에 같은 이름의 파일을 만들면 다음 git pull 이 막힌다.
export AUTOTRADER_DATA_ROOT="$HOME/stock/autotrader/state/repo-data"
fetch_repo_data() {
  local rel f
  for rel in ui/data/macro.json docs/data/prices.json research/strategy-lab/strategies/pbr_value_v1_combined/selection.json; do
    f="$AUTOTRADER_DATA_ROOT/$rel"
    mkdir -p "$(dirname "$f")"
    rm -f "$f.tmp" "$f.etag.tmp"
    [ -f "$f" ] && [ -f "$f.etag" ] || { rm -f "$f.etag"; : > "$f.etag"; }
    if curl -sf --compressed --max-time "${DL_MAX:-60}" --etag-compare "$f.etag" --etag-save "$f.etag.tmp" -o "$f.tmp" "https://raw.githubusercontent.com/wonithink-a11y/stock/main/$rel" && [ -s "$f.tmp" ]; then
      mv "$f.tmp" "$f" && mv "$f.etag.tmp" "$f.etag"      # 끝까지 받은 것만 바꾼다. 실패하면 옛 파일 — 묵으면 관문이 새 매수를 막는다
    fi
    rm -f "$f.tmp" "$f.etag.tmp"
  done
  return 0
}
