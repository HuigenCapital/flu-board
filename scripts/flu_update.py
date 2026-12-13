# -*- coding: utf-8 -*-
"""全国哨点医院流感/新冠阳性率看板 · 自动更新
用法：
  python scripts/flu_update.py                  # 抓官网最新一期，更新看板数据
  python scripts/flu_update.py --pdf            # 同时刷新毒株/暴发疫情/标本数（需下载周报PDF，约7MB）
  python scripts/flu_update.py --html path.html # 指定要更新的看板文件
数据源：中疾控《全国急性呼吸道传染病哨点监测情况》逐周页面（表1）
      + 国家流感中心《流感监测周报》PDF（可选）
"""
import io, re, sys, json, time, urllib.request, ssl, os

CTX = ssl.create_default_context(); CTX.check_hostname = False; CTX.verify_mode = ssl.CERT_NONE
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120'
LIST = 'https://www.chinacdc.cn/jksj/jksj04_14275/'
IVDC = 'https://ivdc.chinacdc.cn/cnic/zyzx/lgzb/'
NAMES = ['新型冠状病毒', '流感病毒', '呼吸道合胞病毒', '腺病毒', '人偏肺病毒', '副流感病毒',
         '普通冠状病毒', '博卡病毒', '鼻病毒', '肠道病毒', '肺炎支原体']


def get(u, raw=False):
    last = None
    for _ in range(3):
        try:
            b = urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': UA}),
                                       timeout=40, context=CTX).read()
            return b if raw else b.decode('utf-8', 'ignore')
        except Exception as e:
            last = e; time.sleep(2)
    raise RuntimeError('抓取失败 %s (%s)' % (u, last))


def find_latest():
    """返回 (year, week, date, url) 最新一期"""
    best = None
    for pu in [LIST] + [LIST + 'index_%d.html' % i for i in (1, 2)]:
        try:
            h = get(pu)
        except Exception:
            continue
        for m in re.finditer(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', h, re.S):
            txt = re.sub(r'<[^>]+>', '', m.group(2)).strip()
            mm = re.search(r'(20\d{2})年第(\d+)周', txt)
            if not mm or '哨点监测情况' not in txt:
                continue
            y, w = int(mm.group(1)), int(mm.group(2))
            if best and (y, w) <= (best[0], best[1]):
                continue
            d = re.search(r'(20\d{2}-\d{2}-\d{2})', txt)
            u = m.group(1)
            full = u if u.startswith('http') else ('https://www.chinacdc.cn' + u if u.startswith('/') else LIST + u)
            best = (y, w, d.group(1) if d else '', full)
        time.sleep(0.3)
    if not best:
        raise RuntimeError('列表页未找到任何一期')
    return best


def parse_page(url):
    h = get(url)
    t = re.sub(r'(?is)<script.*?</script>|<style.*?</style>', ' ', h)
    t = re.sub(r'<[^>]+>', ' ', t).replace('&nbsp;', ' ')
    t = re.sub(r'\s+', '', t)
    ili = re.search(r'（流感样病例百分比）为([\d.]+)%', t)
    rng = re.search(r'（(20\d{2})年(\d{1,2})月(\d{1,2})日[—\-~至]+(\d{1,2})月(\d{1,2})日）', t)
    tab = {}
    for tr in re.findall(r'(?is)<tr[^>]*>(.*?)</tr>', h):
        row = [re.sub(r'\s+', '', re.sub(r'<[^>]+>', '', td).replace('&nbsp;', ' '))
               for td in re.findall(r'(?is)<t[dh][^>]*>(.*?)</t[dh]>', tr)]
        if not row:
            continue
        if row[0] in NAMES:
            nm, rest = row[0], row[1:]
        elif len(row) > 1 and row[1] in NAMES:
            nm, rest = row[1], row[2:]
        else:
            continue
        vals = [x for x in rest if re.match(r'^[+-]?[\d.]+$', x)]
        if len(vals) >= 4:
            tab[nm] = {'out': float(vals[0]), 'out_d': float(vals[1]), 'in': float(vals[2]), 'in_d': float(vals[3])}
    return {
        'ili': float(ili.group(1)) if ili else None,
        'table': tab,
        'range': ('%s-%02d-%02d ~ %s-%02d-%02d' % (rng.group(1), int(rng.group(2)), int(rng.group(3)),
                                                   rng.group(1), int(rng.group(4)), int(rng.group(5)))) if rng else '',
    }


def pdf_facts():
    """从最新一期流感监测周报 PDF 取毒株构成/暴发疫情/标本数/实验室数"""
    h = get(IVDC)
    m = re.search(r'href="([^"]+\.htm)"[^>]*>\s*(20\d{2})\s*年第(\d+)期', h)
    items = re.findall(r'href="(\./\d{6}/t\d+_\d+\.htm)"[^>]*>[^<]*?第\s*(\d+)\s*[周期]', h)
    if not items:
        raise RuntimeError('未找到周报列表')
    items.sort(key=lambda x: int(x[1]), reverse=True)
    rel = items[0][0].lstrip('./')
    page = get('https://ivdc.chinacdc.cn/cnic/zyzx/lgzb/' + rel)
    pdf = re.findall(r'href="([^"]+\.pdf)"', page)
    if not pdf:
        raise RuntimeError('周报页面无PDF链接')
    pu = pdf[0]
    if not pu.startswith('http'):
        pu = 'https://ivdc.chinacdc.cn/cnic/zyzx/lgzb/' + rel.rsplit('/', 1)[0] + '/' + pu.lstrip('./')
    import fitz
    doc = fitz.open(stream=get(pu, raw=True), filetype='pdf')
    t = '\n'.join(p.get_text() for p in doc)
    t = re.sub(r'\s+', '', t)
    out = {}
    m1 = re.search(r'A\(H1N1\)pdm09占比([\d.]+)%.*?A\(H3N2\)占比([\d.]+)%.*?B\(?（?Victoria\)?）?系?占比([\d.]+)%', t)
    if m1:
        out['strains'] = [{'name': 'A(H1N1)pdm09', 'v': float(m1.group(1)), 'c': '#E8622C'},
                          {'name': 'B(Victoria)', 'v': float(m1.group(3)), 'c': '#1F3B5B'},
                          {'name': 'A(H3N2)', 'v': float(m1.group(2)), 'c': '#9AA7B4'}]
    m2 = re.search(r'全国共报告(\d+)起', t)
    if m2:
        out['outbreak'] = int(m2.group(1))
    m3 = re.search(r'检测标本(\d+)份', t)
    if m3:
        out['tested'] = int(m3.group(1))
    m4 = re.search(r'实验室(\d+)家', t)
    if m4:
        out['labs'] = int(m4.group(1))
    return out


def main():
    html_path = '全国哨点医院流感与新冠阳性率监测看板.html'
    use_pdf = False
    args = sys.argv[1:]
    for i, a in enumerate(args):
        if a == '--pdf':
            use_pdf = True
        elif a == '--html' and i + 1 < len(args):
            html_path = args[i + 1]

    H = io.open(html_path, encoding='utf-8').read()
    m = re.search(r'const (MONITOR_DATA(?:_EMBEDDED)?) = (\{.*?\});\n</script>', H, re.S)
    if not m:
        raise SystemExit('未在 %s 中找到 MONITOR_DATA' % html_path)
    VARNAME = m.group(1)
    D = json.loads(m.group(2))

    y, w, date, url = find_latest()
    print('官网最新一期：%d年第%d周（%s）%s' % (y, w, date, url))
    P = parse_page(url)
    if '流感病毒' not in P['table']:
        raise SystemExit('表1解析失败，官网结构可能已改，请人工核对：' + url)

    flu = P['table']['流感病毒']['out']
    ncov = P['table'].get('新型冠状病毒', {}).get('out')
    sari = P['table']['流感病毒']['in']

    wk = [x for x in D['weekly'] if x['y'] == y and x['w'] == w]
    item = {'y': y, 'w': w, 'label': '%dW%02d' % (y, w), 'flu': flu,
            'ncov': ncov, 'ili': P['ili'], 'src': 'cdc'}
    if wk:
        old = dict(wk[0]); old.update(item); wk[0].update(item)
        print('已有该周，已按官网刷新：%s' % item)
        prev = [x for x in D['weekly'] if (x['y'], x['w']) < (y, w)][-1]
    else:
        D['weekly'].append(item)
        D['weekly'].sort(key=lambda x: (x['y'], x['w']))
        prev = D['weekly'][-2]
        print('新增一周：flu %s%%（上周 %s%%，%+.1fpp）｜新冠 %s%%｜ILI %s%%' %
              (flu, prev['flu'], flu - prev['flu'], ncov, P['ili']))

    last = D['weekly'][-1]
    D['meta']['latest'] = {'year': last['y'], 'week': last['w'], 'range': P['range'] or D['meta']['latest']['range'],
                           'publish': date}
    D['meta']['span'] = '%d年第%d周 — %d年第%d周' % (D['weekly'][0]['y'], D['weekly'][0]['w'], last['y'], last['w'])
    D['pathogens_latest'] = [{'name': nm, 'v': P['table'][nm]['out'], 'd': P['table'][nm]['out_d']}
                             for nm in NAMES if nm in P['table']]
    D['facts']['sari_prev'] = round(sari - P['table']['流感病毒']['in_d'], 1)
    D['facts']['sari_flu'] = sari

    if use_pdf:
        try:
            f = pdf_facts()
            if 'strains' in f:
                D['strains'] = f['strains']
            for k in ('outbreak', 'tested', 'labs'):
                if k in f:
                    D['facts'][k] = f[k]
            print('已同步周报PDF：毒株/暴发疫情/标本数')
        except Exception as e:
            print('PDF 同步失败（保留原值）：%s' % e)

    new_js = 'const %s = ' % VARNAME + json.dumps(D, ensure_ascii=False, separators=(',', ':')) + ';\n</script>'
    H2 = H[:m.start()] + new_js + H[m.end():]
    # 覆盖式更新同一个文件（不生成新版本文件），另存一份备份到 tmp/flu_backup/
    os.makedirs('tmp/flu_backup', exist_ok=True)
    bak = 'tmp/flu_backup/' + os.path.basename(html_path).replace('.html', '') + '_' + time.strftime('%Y%m%d_%H%M') + '.html'
    io.open(bak, 'w', encoding='utf-8').write(H)
    io.open(html_path, 'w', encoding='utf-8').write(H2)
    io.open('tmp/flu_data.json', 'w', encoding='utf-8').write(json.dumps(D, ensure_ascii=False, indent=1))
    # 同步到页面同目录的 data.json（部署时前端直接读这个）
    out_dir = os.path.dirname(os.path.abspath(html_path))
    io.open(os.path.join(out_dir, 'data.json'), 'w', encoding='utf-8').write(json.dumps(D, ensure_ascii=False, indent=1))
    print('已更新 %s（%d 周）｜备份 tmp/flu_data.json' % (html_path, len(D['weekly'])))


if __name__ == '__main__':
    main()
