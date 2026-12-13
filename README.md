# 流感/新冠哨点监测看板（自动更新）

静态页面 + 每周自动抓取中疾控数据。

## 结构
- `index.html` — 看板（先 fetch `data.json`，失败回退内嵌快照，离线也能看）
- `data.json` — 数据（页面优先读它）
- `scripts/flu_update.py` — 抓取中疾控最新一期「全国急性呼吸道传染病哨点监测情况」，解表1，改写 `data.json` 与页面内嵌数据
- `.github/workflows/update.yml` — 每周五 09:00（北京时间）自动运行并提交

## 手动更新
```bash
python scripts/flu_update.py --html index.html
```
可选 `--pdf`：额外下载流感监测周报 PDF（约 7MB，需要 `pip install pymupdf`）同步毒株构成/暴发疫情/标本数/实验室数。

## 发布
GitHub 仓库 Settings → Pages → Source 选 `main` / root 即可，网址形如 `https://<用户名>.github.io/<仓库名>/`。

数据源：中国疾控中心、国家流感中心官网公开数据，仅供研究参考。
