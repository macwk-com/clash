"""Compare builds and replay domain rules. No network unless --fetch is passed."""
import argparse
import ipaddress
import json
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from build import DOMAIN, IP, ROOT, UPSTREAM, category, generate, inputs, payload, publish
from upstream import Domains, TAGS, load_sites, snapshots
from update import CDN


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def yaml_config(path):
    try:
        import yaml
    except ImportError:
        ruby = 'puts JSON.generate(YAML.safe_load(File.read(ARGV[0]),aliases:true))'
        return json.loads(subprocess.check_output(['ruby', '-ryaml', '-rjson', '-e', ruby, path]))
    return yaml.safe_load(path.read_text())


STUN = 'AND,((NETWORK,UDP),(DST-PORT,19302),(RULE-SET,TEST / IP,no-resolve)),Test'


def configs(folder):
    configs = [yaml_config(folder / ('mihomo-' + n + '.yaml')) for n in ('router', 'core', 'client')]
    cfg = configs[0]
    for doc, listen in zip(configs, ('0.0.0.0:7874', '0.0.0.0:1053', None)):
        require(doc['dns'].pop('listen', None) == listen, '设备 DNS 监听发生变化')
    for other in configs[1:]:
        for k in ('rules', 'dns', 'rule-providers'):
            require(cfg[k] == other[k], f'三个配置的 {k} 不一致')
        require(list(cfg['dns']['nameserver-policy']) == list(other['dns']['nameserver-policy']),
                'DNS 策略顺序不一致')
    for doc in configs:
        groups = {g['name'] for g in doc['proxy-groups'] + doc['proxies']} | {'DIRECT', 'REJECT'}
        require(any(g['name'] == '直连' and g['type'] == 'direct' for g in doc['proxies']),
                '指定 IP 需要固定的直连出口')
        require(all(line.removesuffix(',no-resolve').rsplit(',', 1)[-1] in groups
                    for line in doc['rules']), '存在未定义的策略组')
    order = cfg['rules']
    require(order[-2:] == ['GEOIP,cn,国内', 'MATCH,漏网之鱼'], '地区兜底顺序错误')
    require(order.index('GEOSITE,youtube,YouTube') < order.index(STUN)
            < order.index('GEOSITE,google,Google'), 'Google 共享测试网段位置错误')
    require([r for r in order if 'TEST / IP' in r] == [STUN], '测试网段须限定 UDP 19302')
    policy = cfg['dns']['nameserver-policy']
    keys = list(policy)
    for key in ('geosite:okx,bybit,binance', 'rule-set:Crypto Extra / Domain'):
        require(key in policy and 'geosite:cn' in policy and keys.index(key) < keys.index('geosite:cn')
                and policy[key] == cfg['dns']['nameserver'],
                f'{key} 应在 cn 之前使用默认境外 DNS')
    for name in ['Direct / IP', 'Claude / IP', 'Claude / Classical']:
        require(any(r.startswith('RULE-SET,' + name + ',') and r.endswith(',no-resolve')
                    for r in order), '缺少 no-resolve ' + name)
    return cfg


def domains(lines):
    return Domains((2, s[2:]) if s.startswith('+.') else (3, s)
                   for s in lines if s and not s.startswith('#'))


def loon_sources(path):
    text = path.read_text().split('[Remote Rule]', 1)[1].split('\n[', 1)[0]
    for line in text.splitlines():
        if line.startswith('https://') and 'enabled=true' in line:
            yield line.split(',')[0], re.search(r'policy=([^,]+)', line)[1]


def download(url, path):
    path.parent.mkdir(exist_ok=True, parents=True)
    subprocess.run(['curl', '-fsSL', '--max-time', '60', '--retry', '2', url, '-o', path], check=True)


def loon_rules(path, data, fetch):
    # Loon local DOMAIN rules precede subscriptions. IP and URL rules require a connection.
    local = path.read_text().split('[Rule]', 1)[1].split('\n[', 1)[0]
    rules = []
    pending = {p.name for p in (ROOT / 'loon').glob('*.list')}
    for line in local.splitlines():
        if line.startswith('DOMAIN,'):
            _, host, group = line.split(',')
            rules.append((group, domains([host])))
    for url, group in loon_sources(path):
        name = Path(urlsplit(url).path).name
        if '/clash@main/loon/' in url:
            if name in ('direct.list', 'direct-ip.list'):
                require(group == ('DIRECT' if name == 'direct-ip.list' else '国内'),
                        f'Loon {name} 直连策略错误')
            pending.remove(name)
            src = ROOT / 'loon' / name
        else:
            require(re.fullmatch(r'https://(magicrule|rule-26r)\.pages\.dev/data/_shared/artifacts/[\w-]+\.list', url),
                    '未识别的 Loon 规则源')
            src = data / 'loon' / name
            if fetch:
                download(url, src)
        types = {'DOMAIN': 3, 'DOMAIN-SUFFIX': 2, 'DOMAIN-KEYWORD': 0}
        lines = [l.split(',') for l in src.read_text().splitlines() if l.startswith('DOMAIN')]
        require(all(row[0] in types for row in lines), f'{name} 出现未知规则类型')
        rules.append((group, Domains((types[r[0]], r[1].lower()) for r in lines)))
    require(not pending, f'Loon 未引用的文件 {pending}')
    return rules


def routing(cfg, sites):
    files = inputs()
    tags = {}
    expected = {n + '.mrs' for n in files if not n.endswith('-loon')}
    expected.update(p.name for p in ROOT.glob('*.yml'))
    for name, provider in cfg['rule-providers'].items():
        url = provider['url']
        filename = url.split('/')[-1]
        if filename == 'category-porn.mrs':
            require(url == CDN + 'meta/geo/geosite/category-porn.mrs', 'Adult 主规则来源变更')
            tags[name] = Domains((2 if l.startswith('DOMAIN-SUFFIX,') else 3, l.split(',')[1])
                                 for l in (ROOT / 'loon/adult.list').read_text().splitlines()
                                 if l.startswith('DOMAIN'))
            continue
        require('/clash@main/' in url and filename in expected, '未知规则源 ' + name)
        expected.remove(filename)
        if provider['behavior'] == 'domain':
            tags[name] = domains(files[Path(filename).stem])
        elif filename.endswith('-keywords.yml'):
            entries = payload('keywords')
            require(entries and all(v.startswith('DOMAIN-KEYWORD,') for v in entries), '关键词表格式错误')
            tags[name] = Domains((0, v.split(',')[1]) for v in entries)
    require(not expected, f'未引用的规则集 {expected}')
    rules = []
    for line in cfg['rules']:
        t, key, *rest = line.split(',')
        if line == STUN:
            continue  # 端口和协议由 IP 用例单独检查
        if t == 'RULE-SET':
            require(key in cfg['rule-providers'], '缺少规则源 ' + key)
            if key in tags:
                rules.append((rest[0], tags[key]))
        elif t == 'GEOSITE':
            rules.append((rest[0], sites[key]))
        elif t == 'DOMAIN':
            rules.append((rest[0], domains([key])))
        elif t == 'DOMAIN-REGEX':
            rules.append((rest[0], Domains([(1, key)])))
        elif t not in ('MATCH', 'GEOIP'):
            raise ValueError('未实现的分流规则 ' + t)
    dns = []
    for k, servers in cfg['dns']['nameserver-policy'].items():
        if isinstance(servers, str):
            require(servers == 'rcode://name_error', '未知 DNS 响应')
            group = 'NXDOMAIN'
        else:
            groups = {s.split('#')[-1] for s in servers}
            require(len(groups) == 1, 'DNS 解析出口不一致')
            group = groups.pop()
        prefix, names = k.split(':', 1)
        for name in names.split(','):
            dns.append((group, (sites if prefix == 'geosite' else tags)[name]))
    return rules, dns


def select(rules, host, fallback='-'):
    return next((group for group, entries in rules if entries.match(host)), fallback)


# 每张自维护表的条目及后缀样例都要落入预期策略组。
OWNERS = {
    'adult-extra': 'Adult', 'anthropic-claude-extra': 'Claude', 'bitget': 'Bitget',
    'crypto-extra': 'Crypto', 'paypal-extra': 'PayPal',
    'block': 'Block', 'devtools-extra': 'DevTools', 'direct-domain': '国内',
    'douyin-extra': '抖音', 'forum': 'Forum', 'plasma-one': 'Plasma One',
    'proxy': '国外', 'test-domain': 'Test',
}


def managed(cfg, sites, rules, loon, dns, watch, errors):
    require(set(OWNERS) == set(DOMAIN) - {'fakeip-filter'}, '每个自维护域名表都需要预期策略')
    all_inputs = inputs()
    count = 0
    for name, owner in OWNERS.items():
        table = domains(all_inputs.get(name + '-loon', all_inputs[name]))
        if watch:
            for host in sorted(table.suffix | table.full):
                hits = watch[host] | {t for t in sites if sites[t].match(host)}
                if hits:
                    print(f'{name} {host} → {select(rules, host)}  上游也匹配 {",".join(sorted(hits))}')
        for host in sorted(table.full | table.suffix | {'audit.' + v for v in table.suffix}):
            count += 1
            actual = select(rules, host), select(loon, host)
            if actual != (owner, owner):
                errors.append(f'{name} {host} 期望 {owner}，实际 {actual}')
            expected = {'Block': 'NXDOMAIN', 'Claude': 'Claude', '国内': 'DIRECT',
                        'PayPal': 'PayPal', 'Crypto': '美国-自动'}.get(owner)
            if expected and select(dns, host) != expected:
                errors.append(f'{host} DNS 应为 {expected}')
            if owner in ('Bitget', 'Plasma One') and select(dns, host) in ('DIRECT', 'NXDOMAIN'):
                errors.append(f'{host} 解析被国内或拦截规则覆盖')
    region = domains(all_inputs['regional-cn-loon'])
    for h in sorted(region.full | region.suffix | {'audit.' + v for v in region.suffix}):
        count += 1
        actual = select(rules, h), select(loon, h)
        if actual != ('国内', '国内'):
            errors.append(f'国区资源 {h} 落入 {actual}')
    print(f'核对 {count} 个自维护及兼容域名样例')


def check_finance(sites, rules, loon, dns, errors):
    owners = {'paypal': 'PayPal', 'wise': 'Wise', 'stripe': 'Stripe', 'redotpay': 'RedotPay',
              'okx': 'Crypto', 'bybit': 'Crypto', 'binance': 'Crypto'}
    # Also replay more specific hosts from other lists, e.g. OpenAI's js.stripe.com.
    known = {h for _, table in rules + loon for h in table.suffix | table.full}
    count = 0
    for tag, owner in owners.items():
        require(tag in sites, f'缺少金融分类 {tag}')
        table = sites[tag]
        cases = table.full | table.suffix | {'audit.' + h for h in table.suffix}
        cases.update(h for h in known if table.match(h))
        for host in sorted(cases):
            count += 1
            target = 'Claude' if host == 'r.stripe.com' or host.endswith('.r.stripe.com') else owner
            actual = select(rules, host), select(loon, host)
            if actual != (target, target):
                errors.append(f'{tag} {host} 期望 {target}，实际 {actual}')
            resolver = select(dns, host, 'default')
            expected = {'PayPal': 'PayPal', 'Claude': 'Claude', 'Crypto': '美国-自动'}.get(target, 'default')
            if resolver != expected:
                errors.append(f'{tag} {host} DNS 期望 {expected}，实际 {resolver}')
    print(f'核对 {count} 个金融和交易所域名样例，含其他上游的子域覆盖')


def fake_domains(lines):
    # A bare * consumes one label. A leading +. also matches the suffix itself.
    entries = []
    for line in lines:
        if not line or line.startswith('#'):
            continue
        if '*' not in line:
            entries.append((2, line[2:]) if line.startswith('+.') else (3, line))
            continue
        prefix = r'^(?:[^.]+\.)*' if line.startswith('+.') else '^'
        pattern = r'\.'.join(r'[^.]+' if x == '*' else re.escape(x)
                             for x in line.removeprefix('+.').split('.'))
        entries.append((1, prefix + pattern + '$'))
    return Domains(entries)


def check_fake(cfg, sites, dns, errors):
    data = inputs()
    section = cfg['dns']
    require(section['enable'] and section['enhanced-mode'] == 'fake-ip'
            and section.get('fake-ip-filter-mode', 'blacklist') == 'blacklist', 'Fake-IP 模式错误')
    filters = section['fake-ip-filter']
    tags = ['private', 'xiaomi-iot', 'category-stun', 'category-ntp', 'category-number-verification-cn']
    tables = {'geosite:' + tag: sites[tag] for tag in tags}
    tables['rule-set:FAKEIP_FILTER / Domain'] = fake_domains(data['fakeip-filter'])
    tables['rule-set:Block / Domain'] = domains(data['block'])
    require(set(filters) == set(tables) and len(filters) == len(tables), 'Fake-IP 例外来源发生变化')
    for k, file in [('FAKEIP_FILTER / Domain', 'fakeip-filter.mrs'), ('Block / Domain', 'block.mrs')]:
        provider = cfg['rule-providers'][k]
        require(provider['behavior'] == 'domain' and provider['url'].endswith('/' + file), k + ' 来源错误')
    cases = json.loads((ROOT / 'tests/fake-ip.json').read_text())
    require(set(cases) == {'real', 'fake', 'NXDOMAIN'}, 'Fake-IP 样例缺少分类')
    # Exercise all local exceptions and blocks, including suffixes and single-label wildcards.
    for name, expected in [('fakeip-filter', 'real'), ('block', 'NXDOMAIN')]:
        table = domains(data[name])
        hosts = table.full | table.suffix | {'audit.' + h for h in table.suffix}
        probes = {h.replace('*', 'probe') for h in hosts}
        cases[expected].extend(sorted(probes.difference(cases[expected])))
    seen = set()
    for expected, hosts in cases.items():
        for h in hosts:
            require(h not in seen, '重复的 Fake-IP 样例 ' + h)
            seen.add(h)
            hits = [k for k in filters if tables[k].match(h)]
            actual = 'fake' if not hits else 'NXDOMAIN' if select(dns, h) == 'NXDOMAIN' else 'real'
            if actual != expected:
                errors.append(f'{h} 期望 {expected}，实际 {actual}，命中 {hits}')
    print(f'核对 {len(seen)} 个 Fake-IP、真实解析和拦截样例')


def check_ip(cfg, errors):
    # Validate provider wiring and CIDR boundaries without resolving a single host.
    tables = {}
    sources = inputs()
    for label, name, group, out in [('Direct / IP', 'direct-ip', '直连', 'direct-ip'),
                                    ('Claude / IP', 'anthropic-ip', 'Claude', 'anthropic-claude-extra'),
                                    ('TEST / IP', 'test-ip', 'Test', 'test')]:
        provider = cfg['rule-providers'][label]
        require(provider['behavior'] == 'ipcidr' and provider['url'].endswith('/' + name + '.mrs'),
                'IP 规则源错配 ' + label)
        rule = STUN if name == 'test-ip' else f'RULE-SET,{label},{group},no-resolve'
        require(rule in cfg['rules'], 'IP 策略错配 ' + label)
        lines = (ROOT / 'loon' / (out + '.list')).read_text().splitlines()
        tables[name] = [ipaddress.ip_network(v) for v in sources[name] if v and not v.startswith('#')]
        for net in tables[name]:
            cidr = f'IP-CIDR{"6" if net.version == 6 else ""},{net},no-resolve'
            if name == 'test-ip':
                require(cidr not in lines, 'Loon 测试网段未限定端口')
                cidr = f'AND,((PROTOCOL,UDP),(DEST-PORT,19302),({cidr}))'
            require(cidr in lines, f'Loon {out} 缺少 {cidr}')
    cases = json.loads((ROOT / 'tests/ip.json').read_text())
    require(set(cases) == {*IP, 'no-override'}, 'IP 用例缺少分类')
    require({str(net) for net in tables['direct-ip']} ==
            {str(ipaddress.ip_network(h)) for h in cases['direct-ip']},
            '直连表必须逐个匹配指定主机，禁止扩大网段')
    for expected, hosts in cases.items():
        for host in hosts:
            ip = ipaddress.ip_address(host)
            actual = next((n for n, nets in tables.items() if any(ip in net for net in nets)), 'no-override')
            if actual != expected:
                errors.append(f'{ip} 期望 {expected}，实际 {actual}')
    print(f'核对 {sum(map(len, cases.values()))} 个 IP 地址及两个客户端的 IP 匹配条件')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--overlap', action='store_true', help='列出上游同时覆盖的条目')
    ap.add_argument('--config', type=Path, default=ROOT.parent / 'config')
    choice = ap.add_mutually_exclusive_group(required=True)
    choice.add_argument('--data', type=Path, help='使用本地上游数据')
    choice.add_argument('--fetch', action='store_true', help='临时下载公共上游规则')
    args = ap.parse_args()
    generated = generate()
    publish(generated, check=True)
    require({p.name for p in ROOT.glob('*.mrs')} == {k for k in generated if k.endswith('.mrs')},
            '存在缺失或孤立的 MRS')
    cfg = configs(args.config)
    names = {r.split(',')[1] for r in cfg['rules'] if r.startswith('GEOSITE,')}
    for k in [*cfg['dns']['fake-ip-filter'], *cfg['dns']['nameserver-policy']]:
        if k.startswith('geosite:'):
            names.update(k[8:].split(','))
    with tempfile.TemporaryDirectory() as tmp:
        data = args.data or Path(tmp)
        if args.fetch:
            download(CDN + 'release/geosite.dat', data / 'geosite.dat')
            for tag in UPSTREAM.values():
                download(CDN + 'meta/geo/geosite/' + tag + '.mrs', data / (tag + '.mrs'))
        watch = {}
        if args.overlap:
            for lines in inputs().values():
                table = domains(lines)
                watch.update({v: set() for v in table.suffix | table.full})
        sites = load_sites(data / 'geosite.dat', names | TAGS, watch)
        stale = []
        for name, lines in snapshots(sites):
            if (ROOT / 'upstream' / (name + '.txt')).read_text().splitlines() != lines:
                stale.append(name)
        for name, tag in UPSTREAM.items():
            if category(name, data / (tag + '.mrs')) != (ROOT / 'loon' / (name + '.list')).read_bytes():
                stale.append(name)
        rules, dns = routing(cfg, sites)
        loon = loon_rules(args.config / 'loon.conf', data, args.fetch)
        cases = json.loads((ROOT / 'tests/routing.json').read_text())
        errors = []
        for host, wanted in cases.items():
            actual = [select(rules, host), select(loon, host), select(dns, host, 'default')]
            if any(v != '*' and v != a for v, a in zip(wanted, actual)) or len(wanted) != 3:
                errors.append(f'{host} 期望 {wanted} 实际 {actual}')
        check_ip(cfg, errors)
        check_fake(cfg, sites, dns, errors)
        managed(cfg, sites, rules, loon, dns, watch, errors)
        check_finance(sites, rules, loon, dns, errors)
        if stale:
            errors.append('上游快照有变动，请先对照 scripts/update.py 输出 ' + ', '.join(stale))
        require(not errors, '\n'.join(errors))
        print(f'三个配置、{len(names)} 个 GeoSite 分类和 {len(cases)} 个域名用例检查通过')


if __name__ == '__main__':
    main()
