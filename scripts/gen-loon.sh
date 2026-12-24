#!/bin/sh
# 把 *.txt（mihomo 格式）转换成 Loon 规则集 loon/*.list（若检测到 mihomo 内核则同步重编有改动的 .mrs）
# 用法：在仓库根目录执行 sh scripts/gen-loon.sh；改了 txt 之后重新跑一次再提交
set -e
cd "$(dirname "$0")/.."
mkdir -p loon

# 域名：+.example.com -> DOMAIN-SUFFIX，其余 -> DOMAIN；保留注释和空行
domain() {
  awk '{
    sub(/\r$/, "")
    if ($0 ~ /^[ \t]*$/ || $0 ~ /^[ \t]*#/) { print; next }
    if ($0 ~ /^\+\./) print "DOMAIN-SUFFIX," substr($0, 3)
    else print "DOMAIN," $0
  }' "$1"
}

# IP：含冒号为 IPv6；统一加 no-resolve
ip() {
  awk '{
    sub(/\r$/, "")
    if ($0 ~ /^[ \t]*$/ || $0 ~ /^[ \t]*#/) { print; next }
    if (index($0, ":")) print "IP-CIDR6," $0 ",no-resolve"
    else print "IP-CIDR," $0 ",no-resolve"
  }' "$1"
}

# classical yaml：取 payload 里的 "- 规则" 行原样输出（跳过 Loon 不支持的 PROCESS-NAME）
classical() {
  awk '{
    sub(/\r$/, "")
    if ($0 ~ /^[ \t]*-[ \t]*/ && $0 !~ /PROCESS-NAME/) { sub(/^[ \t]*-[ \t]*/, ""); print }
  }' "$1"
}

test_rules()   { domain test-domain.txt;   echo; ip test-ip.txt; }
direct_rules() { domain direct-domain.txt; echo; ip direct-ip.txt; }
claude_rules() { domain anthropic-claude-extra.txt; echo; classical anthropic-claude-classical.yml; echo; ip anthropic-ip.txt; }

# gen <输出名> <生成命令...>
gen() {
  out="loon/$1.list"; shift
  { echo "# 由 scripts/gen-loon.sh 自动生成，请修改 *.txt 后重新生成"; echo; "$@"; } > "$out"
  echo "$out: $(grep -c -E '^[A-Z]' "$out") 条"
}

gen block                  domain block.txt
gen proxy                  domain proxy.txt
gen anthropic-claude-extra claude_rules
gen bitget                 domain bitget.txt
gen bybit-eu               domain bybit-eu.txt
gen plasma-one             domain plasma-one.txt
gen douyin-extra           domain douyin-extra.txt
gen forum                  domain forum.txt
gen test                   test_rules
gen direct                 direct_rules

# 若本机存在 mihomo（PATH 或 ClashMac 内核），自动同步重编有改动的 .mrs
MIHOMO="$(command -v mihomo 2>/dev/null || true)"
if [ -z "$MIHOMO" ] && [ -x "/Users/yancary/Library/Application Support/ClashMac/core/mihomo" ]; then
  MIHOMO="/Users/yancary/Library/Application Support/ClashMac/core/mihomo"
fi
if [ -n "$MIHOMO" ]; then
  for f in anthropic-claude-extra bitget block bybit-eu direct-domain douyin-extra fakeip-filter forum plasma-one proxy test-domain; do
    if [ ! -f "$f.mrs" ] || [ "$f.txt" -nt "$f.mrs" ]; then
      "$MIHOMO" convert-ruleset domain text "$f.txt" "$f.mrs"
      echo "$f.mrs: 已重新编译"
    fi
  done
  for f in anthropic-ip direct-ip test-ip; do
    if [ ! -f "$f.mrs" ] || [ "$f.txt" -nt "$f.mrs" ]; then
      "$MIHOMO" convert-ruleset ipcidr text "$f.txt" "$f.mrs"
      echo "$f.mrs: 已重新编译"
    fi
  done
fi
