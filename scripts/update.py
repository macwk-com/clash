"""Preview upstream changes. Only --write updates checked-in snapshots."""
import argparse
import difflib
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from upstream import TAGS, load_sites, snapshots

ROOT = Path(__file__).resolve().parents[1]
CDN = 'https://cdn.jsdelivr.net/gh/MetaCubeX/meta-rules-dat@'


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--data', type=Path, help='本地 geosite.dat 和两个 category MRS 所在目录')
    ap.add_argument('--write', action='store_true', help='更新快照并重建全部输出')
    args = ap.parse_args()
    with TemporaryDirectory() as tmp:
        src = args.data or Path(tmp)
        if not args.data:
            for name in ['geosite.dat', 'category-dev.mrs', 'category-porn.mrs']:
                url = CDN + ('release/' if name.endswith('.dat') else 'meta/geo/geosite/') + name
                subprocess.run(['curl', '-fsSL', '--retry', '2', '--max-time', '90',
                                url, '-o', src / name], check=True)
        sites = load_sites(src / 'geosite.dat', TAGS)
        if not sites['bybit'].covers('bybit.eu') or not sites['anthropic'].match('servd-anthropic-website.b-cdn.net'):
            raise SystemExit('上游覆盖发生变化，请先恢复必要的补充项')
        from build import category, publish, generate
        updates = {}
        for name, lines in snapshots(sites):
            updates['upstream/' + name + '.txt'] = ('\n'.join(lines) + '\n').encode()
        for name, tag in [('devtools', 'category-dev'), ('adult', 'category-porn')]:
            updates['loon/' + name + '.list'] = category(name, src / (tag + '.mrs'))
        for path, content in updates.items():
            target = ROOT / path
            old = target.read_text().splitlines() if target.exists() else []
            for line in difflib.unified_diff(old, content.decode().splitlines(), path, path, lineterm=''):
                print(line)
        if args.write:
            updates.update(generate(updates))
            publish(updates)
        else:
            print('仅对比，确认差异后可加 --write 刷新快照。')


if __name__ == '__main__':
    main()
