"""courts.ie structure discovery (29 Nov 2026). Fetches a handful of public listing pages only, honouring robots.txt
(Crawl-delay 10; /search/ and /docs/ disallowed, not touched). Saves link patterns and pager facts; no judgment text.
Re-use terms: free re-use with the Courts Service named as source (courts.ie Re-use of information page)."""
import json, re, time
from pathlib import Path
from urllib.parse import urljoin
import requests
from lxml import html

OUT = Path("data/ie"); OUT.mkdir(parents=True, exist_ok=True)
UA = {"User-Agent": "act-trigger research"}
BASE = "https://www.courts.ie"
SEEDS = ["/judgments", "/judgments?page=1", "/judgments?items_per_page=100", "/judgments-by-year"]
rep = {}
for s in SEEDS:
    if "/search/" in s or s.startswith("/docs/"):
        continue
    try:
        r = requests.get(BASE + s, headers=UA, timeout=60)
    except requests.RequestException as e:
        rep[s] = {"error": str(e)}; time.sleep(10); continue
    d = {"status": r.status_code, "final_url": r.url, "bytes": len(r.content)}
    if r.status_code == 200:
        t = html.fromstring(r.content)
        hrefs = sorted({urljoin(BASE, h) for h in t.xpath("//a/@href")})
        d["judgment_links"] = [h for h in hrefs if re.search(r"judg|acc/alfresco|view/", h, re.I)][:80]
        d["pager_links"] = [h for h in hrefs if "page=" in h][:20]
        d["forms"] = [{"action": f.get("action"), "fields": f.xpath(".//*[@name]/@name")} for f in t.xpath("//form")]
        rows = t.xpath("//table//tr")
        d["rows"] = len(rows)
        d["row_sample"] = [" | ".join(x.strip() for x in tr.xpath(".//td//text()") if x.strip())[:300] for tr in rows[1:4]]
        d["row_links"] = [tr.xpath(".//a/@href")[:3] for tr in rows[1:4]]
        d["pager_text"] = [x.strip() for x in t.xpath("//*[contains(@class,'pager')]//text()") if x.strip()][:40]
    rep[s] = d
    time.sleep(10)
(OUT / "discover.json").write_text(json.dumps(rep, indent=1))
print(json.dumps(rep, indent=1)[:6000])
