# -*- coding: utf-8 -*-
"""全国哨点医院流感/新冠阳性率看板 · 自动更新
用法：
  python scripts/flu_update.py                  # 抓官网最新一期，更新看板数据
  python scripts/flu_update.py --pdf            # 同时刷新毒株/暴发疫情/标本数（需下载周报PDF，约7MB）
  python scripts/flu_update.py --html path.html # 指定要更新的看板文件
数据源：中疾控《全国急性呼吸道传染病哨点监测情况》逐周页面（表1）
      + 国家流感中心《流感监测周报》PDF（可选）
"""
import io, re, sys, json, time, urllib.request, ssl, os, subprocess

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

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


AUDIT = 'tmp/flu_audit.jsonl'


def audit(rec):
    """每次运行追加一条审计记录（成功/拒绝都写）"""
    os.makedirs('tmp', exist_ok=True)
    rec['ts'] = time.strftime('%Y-%m-%d %H:%M:%S')
    with io.open(AUDIT, 'a', encoding='utf-8') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n')


def refresh_regions():
    """刷新南/北方片区数据（周报 PDF 解析），返回 weeks 列表或 None"""
    try:
        subprocess.run([sys.executable, 'scripts/flu_regions.py', '--weeks', '20'],
                       timeout=900, check=True, stdout=subprocess.DEVNULL)
        j = json.load(io.open('tmp/flu_regions.json', encoding='utf-8'))
        return j.get('weeks') or None
    except Exception as e:
        print('片区数据刷新失败（保留原有）：%s' % e)
        return None


def main():
    html_path = '全国哨点医院流感与新冠阳性率监测看板.html'
    use_pdf = False
    no_regions = False
    args = sys.argv[1:]
    for i, a in enumerate(args):
        if a == '--pdf':
            use_pdf = True
        elif a == '--no-regions':
            no_regions = True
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
        audit({'status': 'reject', 'week': '%dW%02d' % (y, w), 'url': url, 'reason': '表1解析失败'})
        raise SystemExit('表1解析失败，官网结构可能已改，请人工核对：' + url)

    flu = P['table']['流感病毒']['out']
    ncov = P['table'].get('新型冠状病毒', {}).get('out')
    sari = P['table']['流感病毒']['in']

    # ---------- 数据洁净校验：写库前拦截，不合格不落盘 ----------
    warns = []
    checks = {'pathogens_n': len(P['table']), 'ili': P['ili'], 'flu': flu, 'ncov': ncov}
    if len(P['table']) < 11:
        audit({'status': 'reject', 'week': '%dW%02d' % (y, w), 'url': url,
               'reason': '病原体表只解析到 %d 行' % len(P['table'])})
        raise SystemExit('表1只解析到 %d 类病原体（应为 11），中止写入' % len(P['table']))
    if not (0 < (flu or 0) <= 100):
        audit({'status': 'reject', 'week': '%dW%02d' % (y, w), 'url': url, 'reason': 'flu 越界 %s' % flu})
        raise SystemExit('流感阳性率 %s 越界，中止写入' % flu)
    if ncov is not None and not (0 <= ncov <= 100):
        audit({'status': 'reject', 'week': '%dW%02d' % (y, w), 'url': url, 'reason': 'ncov 越界 %s' % ncov})
        raise SystemExit('新冠阳性率 %s 越界，中止写入' % ncov)
    if P['ili'] is not None and not (0 < P['ili'] <= 30):
        audit({'status': 'reject', 'week': '%dW%02d' % (y, w), 'url': url, 'reason': 'ILI 越界 %s' % P['ili']})
        raise SystemExit('ILI%% %s 越界，中止写入' % P['ili'])

    prevrows = [x for x in D['weekly'] if (x['y'], x['w']) < (y, w)]
    prev_flu = prevrows[-1]['flu'] if prevrows else None
    if prev_flu is not None:
        calc = round(flu - prev_flu, 1)
        rep = P['table']['流感病毒']['out_d']
        checks['d_flu_calc'] = calc
        checks['d_flu_reported'] = rep
        if abs(calc - rep) > 0.35:
            warns.append('流感环比不一致：官网标注 %+.1fpp，按两期原文算 %+.1fpp（疑上期订正）' % (rep, calc))
        if abs(calc) > 20:
            audit({'status': 'reject', 'week': '%dW%02d' % (y, w), 'url': url,
                   'reason': '环比跳变 %+.1fpp' % calc, 'checks': checks})
            raise SystemExit('流感环比 %+.1fpp 超 20pp 阈值，疑似解析错误，中止写入' % calc)
        if P['ili'] is not None and prevrows[-1].get('ili') is not None:
            d_ili = round(P['ili'] - prevrows[-1]['ili'], 1)
            checks['d_ili'] = d_ili
            if abs(d_ili) > 4:
                warns.append('ILI%% 环比 %+.1fpp 偏大，请核对原文' % d_ili)
    for wtxt in warns:
        print('[!] ' + wtxt)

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

    if not no_regions:
        rw = refresh_regions()
        if rw:
            D['regions'] = {
                'note': '南方/北方为国家流感中心周报的唯二片区口径，无省级、无城市级；ILI% 与上方全国 ILI% 同口径可比；阳性率来自周报表1（网络实验室全部流感样病例标本，含住院），与上方全国门急诊阳性率口径不同，不可直接比较。',
                'weeks': rw,
            }
            hit = [x for x in rw if x['y'] == y and x['w'] == w]
            if hit:
                r = hit[0]
                if r.get('tested') and r['tested'][2] != D['facts'].get('tested'):
                    warns.append('片区检测数合计 %d 与哨点页 %s 不一致' % (r['tested'][2], D['facts'].get('tested')))
                if r.get('pos') and r.get('pos_rate'):
                    calc_p = round(r['pos'][2] * 100.0 / r['tested'][2], 1) if r.get('tested') else None
                    if calc_p is not None and abs(calc_p - r['pos_rate'][2]) > 0.2:
                        warns.append('片区阳性率算不平：%d/%d=%s%% vs 原文 %s%%' %
                                     (r['pos'][2], r['tested'][2], calc_p, r['pos_rate'][2]))
                print('片区已同步：南 ILI %s%%（前周 %s%%）｜北 ILI %s%%（前周 %s%%）｜阳性率 南 %s%% / 北 %s%%' %
                      (r.get('south_ili'), r.get('south_ili_prev'), r.get('north_ili'),
                       r.get('north_ili_prev'), (r.get('pos_rate') or [None])[0], (r.get('pos_rate') or [None, None])[1]))
            else:
                warns.append('片区数据未覆盖本周 %dW%02d' % (y, w))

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

    # ---------- 注释/页脚文字里的“最新周”同步（原来写死在模板里，每周会变陈） ----------
    fk, lk = D['weekly'][0], D['weekly'][-1]
    notes = []
    for nt in D['meta'].get('note', []):
        nt = re.sub(r'（\d{4}W\d+—\d{4}W\d+，共\d+周）',
                    '（%dW%02d—%dW%02d，共%d周）' % (fk['y'], fk['w'], lk['y'], lk['w'], len(D['weekly'])), nt)
        if '官网表1标注流感' in nt:
            nt = ('个别周次：官网表1标注的环比与两期原文相减不一致（例：第49周标注+6.6pp、按两期原文算+7.1pp），'
                  '差异疑为上期数据订正，本看板保留官网原始值并在图中直接体现。')
        if '周区间写' in nt:
            nt = ('哨点监测页面与《流感监测周报》的周起止日常差 1 天（如 W49：11-29~12-06 vs 11-30~12-06），'
                  '口径差异按哨点页标注。')
        notes.append(nt)
    D['meta']['note'] = notes

    new_js = 'const %s = ' % VARNAME + json.dumps(D, ensure_ascii=False, separators=(',', ':')) + ';\n</script>'
    H2 = H[:m.start()] + new_js + H[m.end():]
    H2 = re.sub(r'（\d{4}年第\d+周—\d{4}年第\d+周，逐周报告）',
                '（%d年第%d周—%d年第%d周，逐周报告）' % (fk['y'], fk['w'], lk['y'], lk['w']), H2)

    def _wkrep(mm):
        period, total, dt = int(mm.group(1)), int(mm.group(2)), mm.group(3)
        return '《流感监测周报》第%d期（第%d期，%s）' % (
            lk['w'], lk['w'] + (total - period), D['meta']['latest'].get('publish') or dt)

    H2 = re.sub(r'《流感监测周报》第(\d+)期（第(\d+)期，(\d{4}-\d{2}-\d{2})）', _wkrep, H2)
    H2 = re.sub(r'《流感监测周报》第(\d+)期\(第(\d+)期\)',
                lambda mm: '《流感监测周报》第%d期(第%d期)' % (lk['w'], lk['w'] + (int(mm.group(2)) - int(mm.group(1)))),
                H2)
    # 覆盖式更新同一个文件（不生成新版本文件），另存一份备份到 tmp/flu_backup/
    os.makedirs('tmp/flu_backup', exist_ok=True)
    bak = 'tmp/flu_backup/' + os.path.basename(html_path).replace('.html', '') + '_' + time.strftime('%Y%m%d_%H%M') + '.html'
    io.open(bak, 'w', encoding='utf-8').write(H)
    io.open(html_path, 'w', encoding='utf-8').write(H2)
    io.open('tmp/flu_data.json', 'w', encoding='utf-8').write(json.dumps(D, ensure_ascii=False, indent=1))
    # 同步到页面同目录的 data.json（部署时前端直接读这个）
    out_dir = os.path.dirname(os.path.abspath(html_path))
    io.open(os.path.join(out_dir, 'data.json'), 'w', encoding='utf-8').write(json.dumps(D, ensure_ascii=False, indent=1))
    audit({'status': 'ok', 'week': '%dW%02d' % (y, w), 'url': url, 'checks': checks,
           'warnings': warns, 'weekly_n': len(D['weekly']),
           'regions_n': len(D.get('regions', {}).get('weeks', [])), 'html': html_path})
    print('已更新 %s（%d 周）｜备份 tmp/flu_data.json' % (html_path, len(D['weekly'])))
    if warns:
        print('[!] 本次有 %d 条提示，见 tmp/flu_audit.jsonl' % len(warns))


if __name__ == '__main__':
    main()
