#!/bin/sh
# 把 rule/*.txt（mihomo 格式）转换成 Loon 规则集 rule/loon/*.list
# 用法：在仓库根目录执行 sh gen-loon.sh；改了 txt 之后重新跑一次再提交
set -e
cd "$(dirname "$0")"
mkdir -p rule/loon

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

# classical yaml：取 payload 里的 "- 规则" 行原样输出（DOMAIN-KEYWORD / IP-ASN 等 Loon 语法相同）
classical() {
  awk '{
    sub(/\r$/, "")
    if ($0 ~ /^[ \t]*-[ \t]*/ && $0 !~ /PROCESS-NAME/) { sub(/^[ \t]*-[ \t]*/, ""); print }
  }' "$1"
}

test_rules()   { domain rule/test-domain.txt;   echo; ip rule/test-ip.txt; }
direct_rules() { domain rule/direct-domain.txt; echo; ip rule/direct-ip.txt; }
claude_rules() { domain rule/anthropic-claude-extra.txt; echo; classical rule/anthropic-claude-classical.yml; echo; ip rule/anthropic-ip.txt; }

# gen <输出名> <生成命令...>
gen() {
  out="rule/loon/$1.list"; shift
  { echo "# 由 gen-loon.sh 自动生成，请修改 rule/*.txt 后重新生成"; echo; "$@"; } > "$out"
  echo "$out: $(grep -c -E '^[A-Z]' "$out") 条"
}

gen block                  domain rule/block.txt
gen proxy                  domain rule/proxy.txt
gen anthropic-claude-extra claude_rules
gen bitget                 domain rule/bitget.txt
gen bybit-eu               domain rule/bybit-eu.txt
gen plasma-one             domain rule/plasma-one.txt
gen douyin-extra           domain rule/douyin-extra.txt
gen test                   test_rules
gen direct                 direct_rules
