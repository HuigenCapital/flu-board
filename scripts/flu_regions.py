# -*- coding: utf-8 -*-
"""南/北方分片区数据抓取（国家流感中心《流感监测周报》PDF）

输出 tmp/flu_regions.json：
  {"updated": "...", "source": "...", "weeks": [
     {"y":2026,"w":49,"label":"2026W49",
      "south_ili":6.4,"south_ili_prev":5.6,
      "north_ili":7.7,"north_ili_prev":6.6,
      "tested":[11400,10570,21970],
      "pos":[3493,4214,7707],"pos_rate":[30.6,39.9,35.1],
      "h1n1":[2274,3693,5967],"h3n2":[212,69,281],"bv":[1007,452,1459],
      "outbreak":485,"pdf":"..."}]}

用法:
  python scripts/flu_regions.py            # 最近 12 周
  python scripts/flu_regions.py --weeks 26
  python scripts/flu_regions.py --only-latest
"""
import io, os, re, sys, json, time, ssl, urllib.request

CTX = ssl.create_default_context(); CTX.check_hostname = False; CTX.verify_mode = ssl.CERT_NONE
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120'
IVDC = 'https://ivdc.chinacdc.cn/cnic/zyzx/lgzb/'
CACHE = 'tmp/flu_pdf_cache'
OUT = 'tmp/flu_regions.json'
SEED = 'regions.json'          # 仓库根目录的持久副本（Actions 无关环境复用，避免每周重下20份PDF）

RE_ENTRY = re.compile(r'href="([^"]+)"[^>]*>\s*(20\d{2})\s*年?\s*第\s*(\d+)\s*周')
RE_ILI_S = re.compile(r'南方省份哨点医院报告的ILI%为([\d.]+)%.{0,40}?前一周(?:水平)?（([\d.]+)%）')
RE_ILI_N = re.compile(r'北方省份哨点医院报告的ILI%为([\d.]+)%.{0,40}?前一周(?:水平)?（([\d.]+)%）')
RE_POSR = re.compile(r'阳性数(?:（%）|\(%\))([\d.]+)\(([\d.]+)%\)([\d.]+)\(([\d.]+)%\)([\d.]+)\(([\d.]+)%\)')
RE_TESTED = re.compile(r'检测数(\d+)')
RE_POS = re.compile(r'阳性数(?:（%）|\(%\))(\d+)(\d+)(\d+)')
RE_OUTBREAK = re.compile(r'全国共报告(\d+)起')
RE_STRAIN = {
    'h1n1': re.compile(r'A\(H1N1\)pdm09(\d+)\([\d.]+%\)(\d+)\([\d.]+%\)(\d+)\([\d.]+%\)'),
    'h3n2': re.compile(r'A\(H3N2\)(\d+)\([\d.]+%\)(\d+)\([\d.]+%\)(\d+)\([\d.]+%\)'),
    'bv': re.compile(r'Victoria(\d+)\([\d.]+%\)(\d+)\([\d.]+%\)(\d+)\([\d.]+%\)'),
}


def get(u, raw=False):
    last = None
    for _ in range(3):
        try:
            b = urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': UA}),
                                       timeout=90, context=CTX).read()
            return b if raw else b.decode('utf-8', 'ignore')
        except Exception as e:
            last = e
            time.sleep(3)
    raise RuntimeError('抓取失败 %s (%s)' % (u, last))


def list_weeks(max_pages=4):
    """返回 [(y, w, page_url)]，新→旧"""
    items, seen = [], set()
    for i in range(1, max_pages + 1):
        u = IVDC if i == 1 else IVDC + 'index_%d.html' % (i - 1)
        try:
            h = get(u)
        except Exception:
            continue
        for m in RE_ENTRY.finditer(h):
            href, y, w = m.group(1), int(m.group(2)), int(m.group(3))
            if (y, w) in seen:
                continue
            seen.add((y, w))
            full = href if href.startswith('http') else (
                'https://ivdc.chinacdc.cn' + href[1:] if href.startswith('/') else IVDC + href.lstrip('./'))
            items.append((y, w, full))
        time.sleep(0.3)
    items.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return items


def pdf_url(page_url):
    h = get(page_url)
    m = re.search(r'href="([^"]+\.pdf)"', h, re.I)
    if not m:
        raise RuntimeError('周报页无PDF: %s' % page_url)
    u = m.group(1)
    if u.startswith('http'):
        return u
    return page_url.rsplit('/', 1)[0] + '/' + u.lstrip('./')


def split_sum(s):
    """PDF 文字抽取后 三个数拼成一串（无分隔），用 a+b=c 反推切分"""
    cands = []
    n = len(s)
    for i in range(4, n - 3):
        for j in range(i + 1, n):
            sa, sb, sc = s[:i], s[i:j], s[j:]
            if sa.startswith('0') or sb.startswith('0') or sc.startswith('0'):
                continue
            a, b, c = int(sa), int(sb), int(sc)
            if a + b == c and 1000 <= a <= 99999 and 100 <= b <= 99999:
                cands.append([a, b, c])
    if not cands:
        return None
    # 优先 总数最小的合法解（避免把前一位数字吞进总数）
    cands.sort(key=lambda x: x[2])
    return cands[0]


def parse_pdf_text(txt, y, w, pdf):
    t = re.sub(r'\s+', '', txt)
    d = {'y': y, 'w': w, 'label': '%dW%02d' % (y, w), 'pdf': pdf}

    m = RE_ILI_S.search(t)
    if m:
        d['south_ili'], d['south_ili_prev'] = float(m.group(1)), float(m.group(2))
    m = RE_ILI_N.search(t)
    if m:
        d['north_ili'], d['north_ili_prev'] = float(m.group(1)), float(m.group(2))

    m = RE_TESTED.search(t)
    if m:
        d['tested'] = split_sum(m.group(1))
    m = RE_POSR.search(t)
    if m:
        d['pos'] = [int(float(m.group(i))) for i in (1, 3, 5)]
        d['pos_rate'] = [float(m.group(i)) for i in (2, 4, 6)]
    else:
        m = RE_POS.search(t)
        if m:
            d['pos'] = [int(x) for x in m.groups()]
    for key, rx in RE_STRAIN.items():
        m = rx.search(t)
        if m:
            d[key] = [int(x) for x in m.groups()]
    m = RE_OUTBREAK.search(t)
    if m:
        d['outbreak'] = int(m.group(1))
    if 'south_ili' not in d or 'north_ili' not in d:
        raise RuntimeError('ILI% 未解析到')
    return d


def sane(x):
    """片区记录自洽性：检测数三段相加成立 + 阳性率=阳性/检测"""
    t, p, pr = x.get('tested'), x.get('pos'), x.get('pos_rate')
    if not (t and p and pr):
        return False
    if len(t) != 3 or t[0] + t[1] != t[2] or t[2] <= 0:
        return False
    if p[2] > t[2]:
        return False
    return abs(round(p[2] * 100.0 / t[2], 1) - pr[2]) <= 0.2


def fetch_week(y, w, page):
    os.makedirs(CACHE, exist_ok=True)
    cp = os.path.join(CACHE, '%dW%02d.pdf' % (y, w))
    cpj = os.path.join(CACHE, '%dW%02d.json' % (y, w))
    if os.path.exists(cpj):
        return json.load(io.open(cpj, encoding='utf-8'))
    pu = pdf_url(page)
    if os.path.exists(cp) and os.path.getsize(cp) > 500000:
        raw = open(cp, 'rb').read()
    else:
        raw = get(pu, raw=True)
        open(cp, 'wb').write(raw)
    import fitz
    doc = fitz.open(stream=raw, filetype='pdf')
    txt = '\n'.join(p.get_text() for p in doc)
    d = parse_pdf_text(txt, y, w, pu)
    io.open(cpj, 'w', encoding='utf-8').write(json.dumps(d, ensure_ascii=False))
    return d


def main():
    args = sys.argv[1:]
    n = 12
    only_latest = False
    for i, a in enumerate(args):
        if a == '--weeks' and i + 1 < len(args):
            n = int(args[i + 1])
        elif a == '--only-latest':
            only_latest = True

    weeks = list_weeks()
    if not weeks:
        raise SystemExit('周报列表为空')
    weeks = weeks[:1] if only_latest else weeks[:n]
    old = {}
    for src in (OUT, SEED):
        if not os.path.exists(src):
            continue
        try:
            for x in json.load(io.open(src, encoding='utf-8'))['weeks']:
                if (x['y'], x['w']) not in old or sane(x):
                    old[(x['y'], x['w'])] = x
        except Exception:
            pass

    got, bad = [], []
    for y, w, page in weeks:
        if (y, w) in old and only_latest is False and sane(old[(y, w)]):
            got.append(old[(y, w)])
            continue
        try:
            d = fetch_week(y, w, page)
            got.append(d)
            print('OK %dW%02d 南ILI %s%% 北ILI %s%% 阳性率 %s' % (
                y, w, d.get('south_ili'), d.get('north_ili'), d.get('pos_rate')))
        except Exception as e:
            bad.append('%dW%02d %s' % (y, w, e))
            print('FAIL %dW%02d %s' % (y, w, e))
        time.sleep(0.4)

    got.sort(key=lambda x: (x['y'], x['w']))
    out = {'updated': time.strftime('%Y-%m-%d %H:%M'),
           'source': '国家流感中心《流感监测周报》PDF（表1+正文）', 'weeks': got}
    io.open(OUT, 'w', encoding='utf-8').write(json.dumps(out, ensure_ascii=False, indent=1))
    io.open(SEED, 'w', encoding='utf-8').write(json.dumps(out, ensure_ascii=False, indent=1))
    print('写入 %s：%d 周（失败 %d）' % (OUT, len(got), len(bad)))
    if bad:
        print('失败清单：' + '; '.join(bad))


if __name__ == '__main__':
    main()
