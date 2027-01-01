"""Read MetaCubeX geosite.dat without loading or executing any subscription."""
from pathlib import Path
import re


def fields(buf):
    # GeoSiteList, GeoSite, Domain and Attribute use varint and length-delimited fields.
    pos = 0

    def varint():
        nonlocal pos
        result = 0
        for shift in range(0, 70, 7):
            b = buf[pos]
            pos += 1
            result |= (b & 127) << shift
            if b < 128:
                return result
        raise ValueError("invalid GeoSite varint")

    while pos < len(buf):
        key, value = varint(), varint()
        if key & 7 == 2:
            if pos + value > len(buf):
                raise ValueError("truncated GeoSite field")
            pos += value
            value = buf[pos-value:pos]
        elif key & 7:
            raise ValueError(f"unsupported GeoSite wire type {key & 7}")
        yield key >> 3, value


class Domains:
    def __init__(self, entries):
        self.full, self.suffix, self.patterns = set(), set(), []
        for kind, value in entries:
            if kind == 3:
                self.full.add(value)
            elif kind == 2:
                self.suffix.add(value)
            elif kind in (0, 1):
                self.patterns.append(re.compile(value if kind else re.escape(value)))
            else:
                raise ValueError(f"unknown GeoSite type {kind}")

    def match(self, host):
        return (host in self.full or self.covers(host)
                or any(p.search(host) for p in self.patterns))

    def covers(self, host):
        parts = host.split('.')
        return any('.'.join(parts[i:]) in self.suffix for i in range(len(parts)))

    def lines(self):
        if self.patterns:
            raise ValueError("cannot convert keywords/regex to domain suffixes")
        return sorted(self.full | {'+.' + s for s in self.suffix})


def load_sites(path, names, watch=None):
    result = {}
    tags = {name.split('@')[0] for name in names}
    for key, raw in fields(Path(path).read_bytes()):
        if key != 1:
            continue
        data = list(fields(raw))
        tag = next(v for k, v in data if k == 1).decode().lower()
        if tag not in tags and not watch:
            continue
        entries = []
        for k, domain in data:
            if k != 2:
                continue
            items = list(fields(domain))
            obj = dict(items)
            name = obj[2].decode().lower()
            if watch and obj.get(1) in (2, 3) and name in watch:
                watch[name].add(tag)
            if tag not in tags:
                continue
            attrs = {dict(fields(v))[1].decode().lower() for n, v in items if n == 3}
            entries.append((obj.get(1, 0), name, attrs))
        for name in names:
            base, _, attr = name.partition('@')
            if base == tag:
                subset = [(kind, v) for kind, v, attrs in entries if not attr or attr in attrs]
                if subset:
                    result[name] = Domains(subset)
    missing = set(names) - result.keys()
    if missing:
        raise ValueError(f"GeoSite 缺少分类 {sorted(missing)}")
    return result


GROUPS = {'forum': ['nodeseek', 'linuxdo'], 'claude': ['sentry', 'intercom', 'hcaptcha']}
REGIONAL = ('category-game-platforms-download@cn', 'steam@cn', 'nvidia@cn',
            'aws-cn', 'azure@cn', 'apple-update')
TAGS = {*REGIONAL, 'connectivity-check', 'apple@cn', 'category-dev', 'bybit', 'anthropic', *sum(GROUPS.values(), [])}


def snapshots(sites):
    # Keep the narrower of two overlapping suffixes. A full host can also match
    # a parent suffix or a regex, e.g. download.developer.apple.com.
    apple, dev = sites['apple@cn'], sites['category-dev']
    full = {x for x in apple.full if dev.match(x)} | {x for x in dev.full if apple.match(x)}
    suffix = {x for x in apple.suffix if dev.covers(x)} | {x for x in dev.suffix if apple.covers(x)}
    if not (full or suffix):
        raise ValueError("空的 Apple 交集，检查上游")
    shared = Domains((2, s) for s in suffix)
    lines = sorted({'+.' + x for x in suffix} | {x for x in full if not shared.covers(x)})
    yield 'apple-dev-cn', ['# GeoSite apple@cn ∩ category-dev', *lines]
    # Restrict the snapshot to probe names. Do not bypass all of www.gstatic.com
    # or turn new suffixes in the upstream into wildcard DNS exceptions.
    probes = sites['connectivity-check']
    names = probes.full | probes.suffix
    probe = re.compile(r'^(?:conn\d+|connect|connectivity(?:-?check)?|networkcheck|nmcheck|'
                       r'network-test|detectportal|firefox-portal-detection|ipv6check-(?:http|udp))\.')
    exact = {v for v in names if probe.match(v)}
    exact.update(names & {'captive.apple.com', 'cp.cloudflare.com', 'edge-http.microsoft.com',
                          'ping.archlinux.org', 'redirect.archlinux.org', 'test.steampowered.com',
                          'wifi.vivo.com.cn'})
    suffixes = {'msftconnecttest.com', 'msftncsi.com'}
    if not suffixes <= probes.suffix or not {'captive.apple.com', 'connectivitycheck.gstatic.com'} <= exact:
        raise ValueError('联网检测分类出现缺失，需复核')
    yield 'connectivity', ['# GeoSite connectivity-check 经筛选的联网检测主机',
                           *sorted(exact), *sorted('+.' + s for s in suffixes)]

    # Loon can consume exact hosts and suffixes. Leave GeoSite regexes to Mihomo.
    # Apple sign-in, payments and general services retain their normal policy.
    cn = sites['apple@cn']
    exact = {h for h in cn.full if h.endswith('.cn') or h.startswith(
        ('iosapps.itunes.', 'osxapps.itunes.', 'adcdownload.apple.com', 'downloaddispatch.itunes.'))}
    suffixes = {s for s in cn.suffix if s.endswith('.cn') or s == 'captive.apple.com'}
    for tag in REGIONAL:
        exact.update(sites[tag].full)
        suffixes.update(sites[tag].suffix)
    # Developers' Chinese endpoints and Azure Container Registry already match Direct earlier.
    suffixes.difference_update(suffix | {'azurecr.cn'})
    parents = Domains((2, s) for s in suffixes)
    exact = {h for h in exact if h not in full and not parents.covers(h)}
    yield 'regional-cn', ['# GeoSite 国区下载、云服务和系统更新，保留精确主机与后缀的区别',
                         *sorted(exact), *sorted('+.' + s for s in suffixes)]
    for name, tags in GROUPS.items():
        yield name, [line for tag in tags for line in ['# GeoSite ' + tag, *sites[tag].lines()]]
