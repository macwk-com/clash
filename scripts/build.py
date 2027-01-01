"""Build the local MRS and Loon files from the same inputs, with no network by default."""
import argparse
import ipaddress
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory, NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = 'adult-extra anthropic-claude-extra bitget block crypto-extra devtools-extra direct-domain douyin-extra fakeip-filter forum paypal-extra plasma-one proxy test-domain'.split()
IP = ['anthropic-ip', 'direct-ip', 'test-ip']
UPSTREAM = {'devtools': 'category-dev', 'adult': 'category-porn'}
MIHOMO = os.getenv('MIHOMO') or shutil.which('mihomo') or str(
    Path.home() / 'Library/Application Support/ClashMac/core/mihomo')


def convert(behavior, fmt, source, output):
    if not shutil.which(MIHOMO):
        raise SystemExit('找不到 mihomo，请将 MIHOMO 指向可执行文件')
    subprocess.run([MIHOMO, 'convert-ruleset', behavior, fmt, source, output], check=True)
    if not output.stat().st_size:
        raise ValueError(f'空的转换结果 {output.name}')


def validate(name, lines, networks):
    seen = set()
    for v in lines:
        if not v or v.startswith('#'):
            continue
        if v in seen:
            raise ValueError(f'{name} 重复 {v}')
        seen.add(v)
        if name in IP:
            net = ipaddress.ip_network(v)
            for other, src in networks.items():
                if net.version == other.version and net.overlaps(other):
                    raise ValueError(f'{name} {net} 与 {src} {other} 重叠')
            networks[net] = name
        elif not re.fullmatch(r'(\+\.)?([a-z0-9_*-]+\.)*[a-z0-9_*-]+', v) or (
                '*' in v and (name != 'fakeip-filter' or
                              any('*' in x and x != '*' for x in v.split('.')) or
                              not any(x not in ('+', '*') for x in v.split('.')))):
            raise ValueError(f'{name} 非法域名 {v}')
    if not seen:
        raise ValueError(f'{name} 为空')
    if name not in IP:
        for v in seen:
            labels = v.removeprefix('+.').split('.')
            for i in range(1 if v.startswith('+.') else 0, len(labels)):
                parent = '+.' + '.'.join(labels[i:])
                if parent in seen:
                    raise ValueError(f'{name} {v} 已被 {parent} 覆盖')


def loon(lines, ip=False, stun=False):
    for v in lines:
        if not v or v.startswith('#'):
            yield v
        elif ip:
            cidr = ('IP-CIDR6,' if ':' in v else 'IP-CIDR,') + v + ',no-resolve'
            yield f'AND,((PROTOCOL,UDP),(DEST-PORT,19302),({cidr}))' if stun else cidr
        else:
            yield 'DOMAIN-SUFFIX,' + v[2:] if v.startswith('+.') else 'DOMAIN,' + v


def category(name, path=None):
    tag = UPSTREAM[name]
    url = f'https://cdn.jsdelivr.net/gh/MetaCubeX/meta-rules-dat@meta/geo/geosite/{tag}.mrs'
    with TemporaryDirectory() as tmp:
        if not path:
            path = Path(tmp) / (tag + '.mrs')
            subprocess.run(['curl', '-fsSL', '--max-time', '60', url, '-o', path], check=True)
        dest = Path(tmp) / 'domains.txt'
        convert('domain', 'mrs', path, dest)
        lines = dest.read_text().splitlines()
        if not lines or any('*' in x or ',' in x for x in lines):
            raise ValueError(f'{tag} 含有 Loon 无法直接转换的条目')
        header = [f'# 来源 {url}', f'# 由 sh scripts/gen-loon.sh --refresh-{name} 生成']
        return ('\n'.join([*header, *loon(lines)]) + '\n').encode()


def payload(name):
    lines = (ROOT / f'anthropic-claude-{name}.yml').read_text().splitlines()
    if lines[0] != 'payload:' or not all(line.startswith('  - ') for line in lines[1:]):
        raise ValueError(f'{name} 需要单行 payload 规则')
    return [line[4:] for line in lines[1:]]


def inputs(updates=None):
    def snapshot(name):
        path = 'upstream/' + name + '.txt'
        raw = updates[path] if updates and path in updates else (ROOT / path).read_bytes()
        return raw.decode().splitlines()

    data = {n: (ROOT / (n + '.txt')).read_text().splitlines() for n in DOMAIN + IP}
    for name, extra in [('direct-domain', 'apple-dev-cn'), ('fakeip-filter', 'connectivity')]:
        data[name].extend(['', *snapshot(extra)])
    for name, extra in [('forum', 'forum'), ('anthropic-claude-extra', 'claude'),
                        ('test-domain', 'vultr-loon')]:
        data[name + '-loon'] = [*data[name], '', *snapshot(extra)]
    data['regional-cn-loon'] = snapshot('regional-cn')
    networks = {}
    for name, lines in data.items():
        validate(name, lines, networks)
    return data


def generate(updates=None):
    data = inputs(updates)
    result = {}
    with TemporaryDirectory() as tmp:
        for name in DOMAIN + IP:
            src = Path(tmp) / (name + '.txt')
            src.write_text('\n'.join(data[name]) + '\n')
            output = src.with_suffix('.mrs')
            convert('ipcidr' if name in IP else 'domain', 'text', src, output)
            result[output.name] = output.read_bytes()

    for name in DOMAIN:
        if name == 'fakeip-filter':
            continue
        target = name.removesuffix('-domain')
        lines = ['# 由 scripts/gen-loon.sh 自动生成，请修改 *.txt 后重新生成', '']
        lines.extend(loon(data.get(name + '-loon', data[name])))
        if name == 'anthropic-claude-extra':
            lines.extend(['', *payload('keywords')])
            lines.extend(v for v in payload('classical') if not v.startswith('PROCESS-NAME,'))
        ip = {'test': 'test-ip', 'anthropic-claude-extra': 'anthropic-ip'}.get(target)
        if ip:
            lines.extend(['', *loon(data[ip], ip=True, stun=ip == "test-ip")])
        result['loon/' + target + '.list'] = ('\n'.join(lines) + '\n').encode()
    result['loon/regional-cn.list'] = ('\n'.join(loon(data['regional-cn-loon'])) + '\n').encode()
    lines = ['# 由 direct-ip.txt 自动生成，独立于国内策略组', *loon(data['direct-ip'], ip=True)]
    result['loon/direct-ip.list'] = ('\n'.join(lines) + '\n').encode()
    return result


def publish(outputs, check=False):
    changed = []
    for name, content in outputs.items():
        path = ROOT / name
        if path.exists() and path.read_bytes() == content:
            continue
        changed.append(name)
        if not check:
            path.parent.mkdir(exist_ok=True)
            with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
                tmp.write(content)
            os.chmod(tmp.name, 0o644)
            os.replace(tmp.name, path)
    if check and changed:
        raise SystemExit('生成文件未同步 ' + ', '.join(changed))
    print(f'已核对 {len(outputs)} 个输出，更新 {len(changed)} 个')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--check', action='store_true')
    g = ap.add_mutually_exclusive_group()
    for name in UPSTREAM:
        g.add_argument('--refresh-' + name, nargs='?', const='')
    args = ap.parse_args()
    outputs = generate()
    for name in UPSTREAM:
        path = getattr(args, 'refresh_' + name)
        if path is not None:
            outputs['loon/' + name + '.list'] = category(name, path)
    publish(outputs, args.check)
