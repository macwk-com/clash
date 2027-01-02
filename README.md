# 分流规则维护

在本仓库根目录执行。需要 Python 3.9+ 和 Mihomo。脚本优先使用环境变量 `MIHOMO` 指向的内核，其次查找 PATH 和 macOS 的 ClashMac。完整检查另外需要 PyYAML 或带 YAML 的 Ruby，默认读取同级 config 目录中的三个 Mihomo 配置和 loon.conf。联网时只下载公共规则。

## 修改自维护规则

```sh
sh scripts/build.sh
sh scripts/build.sh --check
python3 -B scripts/check.py --fetch
```

第一条离线重建 MRS 和 Loon。第二条只对照产物，即使文件时间戳相同也会重编验证。第三条检查分流、DNS、规则顺序、上游快照及 Loon 兼容性。可加 --overlap 查看自维护条目与上游的重叠，加 --config 指向其他配置目录。原来的 sh scripts/gen-loon.sh 入口仍可用。

- 顶层 txt 中，普通域名精确匹配，+. 前缀包含根域名和子域名。IP 文件使用 CIDR。仅 fakeip-filter.txt 使用单层通配符。
- Claude 的两个域名关键词同时用于 DNS 和分流，单独维护在 anthropic-claude-keywords.yml。内核提示 Classical 在 DNS 中只匹配域名规则是预期行为。ASN 和进程只用于分流。
- 直连域名表由 direct-domain.txt 和 upstream/apple-dev-cn.txt 一起生成。请勿用单个 txt 手工覆盖 direct-domain.mrs。Apple 交集按精确主机和父域匹配计算，覆盖下载与地图资源，同时维持原 DNS 优先级。
- Loon 的论坛和 Claude 列表额外合入 upstream 下的对应快照。vultr-loon.txt 单独维护 Loon 3.2 兼容的测速主机，Mihomo 使用域名正则。请勿手改生成的 loon/*.list。
- tests/routing.json 每行依次是 Mihomo 域名策略、Loon 域名策略、Mihomo DNS 策略。星号跳过该项，短横线表示没有匹配域名规则，实际连接仍可能命中 IP 规则或最终兜底。paypal.cn 保留两端原有差异。
- tests/ip.json 核对各 IP 表边界。no-override 表示不应强制进入本地 IP 表，后续仍会执行 GeoIP 或最终兜底。新增服务器直连时优先按单个 /32 或 /128 添加，核实用途后同步用例。
- Google 共享测试网段只在 UDP 19302 时匹配 Test。Mihomo 在主配置引用带条件的 MRS，Loon 在 test.list 中生成逻辑规则。明确的 STUN 域名继续优先匹配 Test。
- 检查器按域名进行静态回放，检查关键 IP 规则位置和本地网段冲突。它无法代替真机的 ASN、进程、URL、DNS 缓存或实际出站测试。

## 兼容性与分流边界

- 指定服务器用 direct-ip.txt 单独管理。Mihomo 交给固定的直连节点，Loon 的 direct-ip.list 使用 DIRECT，均带 no-resolve。通过域名连接时，只有已经取得的目标 IP 才能命中这类规则。
- Fake-IP 由 [Mihomo 的 DNS 过滤规则](https://wiki.metacubex.one/config/dns/)控制。GeoSite 管理 private、xiaomi-iot、category-stun、category-ntp 和 category-number-verification-cn。fakeip-filter.mrs 合并个人例外与 upstream/connectivity.txt 中的[专用联网检测主机](https://github.com/v2fly/domain-list-community/blob/master/data/connectivity-check)，保留 www.gstatic.com 等共享主机的正常映射。跳过映射后仍需可用的 DNS 上游，本地私有主机名需由局域网 DNS 或 hosts 提供记录。
- tests/fake-ip.json 独立检查真实解析、虚拟地址和 DNS 拦截，含多级子域及通配符边界。普通 STUN 只改变 DNS 处理，流量仍按原有规则选择出口。
- Loon 的 regional-cn.list 来自 upstream/regional-cn.txt，涵盖国区游戏下载、AWS、Azure、Nvidia、Apple 更新与部分下载服务。仅转换准确域名和后缀，保留 Apple 账号、购买和国际站点策略。不把 GeoSite 正则展开成整个共享 CDN。核对 [Apple 更新主机](https://support.apple.com/en-us/101555) 时同时检查登录和商店用例。
- Copilot 专用主机参考 [GitHub 官方清单](https://docs.github.com/en/copilot/reference/copilot-allowlist-reference)，保留 api.github.com 的 GitHub 策略。镜像仓库参考 [Docker 官方清单](https://docs.docker.com/desktop/enterprise/allow-list/) 与 [Artifact Registry](https://cloud.google.com/artifact-registry/docs/docker/names)。
- PCDN 条目参考 [Sukka 的规则](https://github.com/SukkaW/Surge/blob/master/Source/non_ip/reject-no-drop.conf)，只选具体主机或专用后缀。新增拦截时同步检查平台主站、普通 CDN 与下载域名。
- 发布时先更新规则仓库，确认 CDN 能下载配置引用的所有新增 MRS 和 Loon 列表，再更新配置仓库。现有设备需刷新订阅和规则集。

## 金融和钱包域名

- Bitget Wallet 的[开放 API](https://web3.bitget.com/en/docs/authentication)、[TON 桥](https://web3.bitget.com/en/docs/connect/adaptor/tonconnect)和[唤起链接](https://web3.bitget.com/en/docs/configuration/deeplink)按主机补齐。Plasma One 沿用现有 Privy 策略，补入 [Privy RPC](https://docs.privy.io/security/implementation-guide/content-security-policy)。其他应用调用同一服务时也会命中。
- crypto-extra.txt 收录 [Bybit REST](https://bybit-exchange.github.io/docs/v5/guide)、[WebSocket](https://bybit-exchange.github.io/docs/v5/ws/connect)、[Binance TH](https://www.binance.th/api-docs/en/) 和 [Binance TR](https://www.binance.tr/apidocs/) 的地区接口。OKX、Bybit、Binance 的 GeoSite 分类在 cn 之前使用默认境外 DNS，连接仍由 Crypto 决定。
- paypal-extra.txt 覆盖 [Braintree 支付 API](https://developer.paypal.com/braintree/docs/guides/fastlane/advanced-option)，解析跟随 PayPal。[Wise](https://docs.wise.com/guides/developer/environments) 和 [RedotPay](https://docs.redotpay.com/docs/en/api-reference/getting-started) 的沙箱以及 [Stripe Terminal](https://docs.stripe.com/ips) 的专用主机在四份配置中精确匹配。Loon 将 js.stripe.com 优先交给 Stripe，两端均保留 r.stripe.com 的 Claude 策略。
- check.py 会从七个金融和交易所 GeoSite 分类提取域名，核对两端分流、Mihomo DNS，以及其他列表收录的更具体子域。Loon 独有的关键词或额外域名不自动扩展到 Mihomo。域名分流表只用于选择出口，不能用于判断网站真伪。
- [Bitget Wallet 行情 WebSocket](https://web3.bitget.com/en/docs/market/websocket)、钱包网页 API 和图片资源按主机匹配。OKX 的 contentmx.okcoin.com、Bybit 日本区接口和多家交易所共用的 www.turingfraud.net 归 Crypto。Mihomo 在 cn 之前将 Crypto Extra 交给默认境外 DNS。Loon 只同步分流，保留独立的 DNS 设置。

## 共享服务与精确匹配

- [OpenAI 网络清单](https://help.openai.com/en/articles/9247338-network-recommendations-for-chatgpt-errors-on-web-and-apps)中的六个 WorkOS 主机由 Mihomo 精确匹配，Loon 使用 OpenAI 订阅。其他租户不扩大匹配，Stripe 图片主机两端单独指定。共享主机上的所有请求都会使用同一策略。
- [Gradle Wrapper](https://docs.gradle.org/current/userguide/gradle_wrapper.html)、[插件仓库和重定向下载](https://plugins.gradle.org/docs/mirroring)及 repo1.maven.org 只补具体主机。BrowserScan 的随机检测主机只匹配 ipv4.surfsharkdns.com 及其子域，Test 不改变 DNS 出口。
- B 站仅在现有规则上增加 mcdn.bilivideo.com 后缀。保留 upos-sz-302kodo 和 upos-sz-302ppio 的普通视频分流，防止扩大拦截范围。

## 更新上游快照

```sh
python3 -B scripts/update.py
python3 -B scripts/update.py --write
python3 -B scripts/check.py --fetch --overlap
```

先看差异，确认后再写入。更新只覆盖自动生成的快照与产物，不会主动删除个人规则。上游收录某个域名后仍需核对最终策略和优先级。重叠本身不算错误。

如需复用同一份离线数据，update.py 可指定 --data 目录，内含 geosite.dat、category-dev.mrs 和 category-porn.mrs。check.py 以 --data 替换 --fetch 时，还需在该目录的 loon 子目录放入配置引用的 MagicRule 原文件。上游来自 [MetaCubeX](https://github.com/MetaCubeX/meta-rules-dat)，Vultr 主机可参考[地区测速列表](https://cloudpickguide.com/vultr-speed-test/)。
