#!/usr/bin/env python3
"""Health check for lithuaniadiscovery.com.

Reads the live sitemap, opens every page like a visitor would (without running
JavaScript), and checks that pages, images, scripts, styles and internal links
all load. Also checks robots.txt, sitemap.xml, llms.txt, the Supabase data the
app needs, and the CDN libraries the app loads. Optionally checks external
links (businesses' own websites) for 404s and dead domains.

Exit code 1 means something real is broken, so GitHub marks the run as failed
and emails the owner. Warnings are listed in the run summary but do not fail.

Standard library only, so nothing needs installing.
"""
import concurrent.futures as cf
import json
import os
import re
import socket
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

SITE = "https://lithuaniadiscovery.com"
HOSTS = {"lithuaniadiscovery.com", "www.lithuaniadiscovery.com"}
# For local testing only: fetch from another base URL (e.g. a local server)
# while still treating links to lithuaniadiscovery.com as internal.
FETCH_BASE = os.environ.get("FETCH_BASE", SITE).rstrip("/")
CHECK_EXTERNAL = os.environ.get("CHECK_EXTERNAL", "false").strip().lower() == "true"
SKIP_SUPABASE = os.environ.get("SKIP_SUPABASE", "false").strip().lower() == "true"
WORKERS = 8
UA = ("Mozilla/5.0 (compatible; LithuaniaDiscoveryHealthCheck/1.0; "
      "+https://lithuaniadiscovery.com/)")
SKIP_INTERNAL_PREFIXES = ("/cdn-cgi/", "/admin/")
# Sites that block automated checks or that we don't need to verify.
SKIP_EXTERNAL_DOMAINS = (
    "google.com", "google.lt", "goo.gl", "googleapis.com", "gstatic.com",
    "googletagmanager.com", "facebook.com", "fb.com", "instagram.com",
    "wa.me", "whatsapp.com", "linkedin.com", "tiktok.com", "twitter.com",
    "x.com", "youtube.com", "youtu.be", "t.me", "reddit.com", "booking.com",
    "tripadvisor.com", "airbnb.com", "unpkg.com", "schema.org", "w3.org",
)

errors = []    # things that are broken: fail the run
warnings = []  # worth a look, do not fail the run
stats = {}


def add(bucket, category, url, detail, refs=None):
    bucket.append({"category": category, "url": url, "detail": detail,
                   "refs": sorted(refs or [])[:3], "nrefs": len(refs or [])})


# ---------------------------------------------------------------- fetching
class Result:
    def __init__(self, url):
        self.url = url
        self.status = None
        self.final_url = url
        self.headers = {}
        self.body = b""
        self.error = None

    @property
    def ok(self):
        return self.status is not None and 200 <= self.status < 300

    def text(self):
        return self.body.decode("utf-8", "replace")

    def header(self, name):
        for k, v in self.headers.items():
            if k.lower() == name.lower():
                return v
        return ""

    def cloudflare_challenge(self):
        if self.status not in (403, 429, 503):
            return False
        return (self.header("cf-mitigated").lower() == "challenge"
                or b"challenge-platform" in self.body[:20000])


def to_fetch_url(url):
    """Map a canonical lithuaniadiscovery.com URL onto FETCH_BASE."""
    p = urllib.parse.urlsplit(url)
    if p.netloc in HOSTS and FETCH_BASE != SITE:
        return FETCH_BASE + (p.path or "/") + (("?" + p.query) if p.query else "")
    return url


def fetch(url, method="GET", headers=None, timeout=25, retries=2,
          retry_404=False, max_bytes=3_000_000):
    res = Result(url)
    hdrs = {"User-Agent": UA, "Accept": "*/*", "Accept-Language": "en,he;q=0.8"}
    hdrs.update(headers or {})
    target = to_fetch_url(url)
    for attempt in range(retries + 1):
        res.error, res.status, res.body = None, None, b""
        try:
            req = urllib.request.Request(target, headers=hdrs, method=method)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                res.status = r.status
                res.final_url = r.geturl()
                res.headers = dict(r.headers)
                if method != "HEAD":
                    res.body = r.read(max_bytes)
        except urllib.error.HTTPError as e:
            res.status = e.code
            res.final_url = e.geturl() or target
            res.headers = dict(e.headers or {})
            try:
                res.body = e.read(50_000)
            except Exception:
                pass
        except Exception as e:  # DNS, TLS, timeout, connection reset ...
            res.error = e
        transient = (res.error is not None
                     or res.status in (429, 500, 502, 503, 504)
                     or (retry_404 and res.status == 404))
        if not transient or attempt == retries:
            break
        time.sleep(10 if res.status == 404 else 3 * (attempt + 1))
    return res


def describe(res):
    if res.error is not None:
        return error_kind(res.error)
    if res.cloudflare_challenge():
        return f"HTTP {res.status} (Cloudflare חסם את הבדיקה, לא בהכרח תקלה באתר)"
    return f"HTTP {res.status}"


def error_kind(exc):
    reason = getattr(exc, "reason", exc)
    if isinstance(reason, socket.gaierror):
        return "הדומיין לא קיים (DNS)"
    if isinstance(reason, ssl.SSLCertVerificationError):
        return "תעודת אבטחה (SSL) לא תקינה"
    if isinstance(reason, (socket.timeout, TimeoutError)):
        return "לא ענה בזמן (timeout)"
    text = str(reason)
    if "timed out" in text:
        return "לא ענה בזמן (timeout)"
    return text[:120]


# ---------------------------------------------------------------- parsing
class PageParser(HTMLParser):
    ASSET_LINK_RELS = {"stylesheet", "icon", "shortcut", "apple-touch-icon",
                       "manifest", "preload", "modulepreload", "search"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self._in_title = False
        self.robots = []
        self.canonical = None
        self.assets = []   # (kind, raw url)
        self.links = []    # raw hrefs of <a> and hreflang alternates

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "title":
            self._in_title = True
        elif tag == "meta":
            name = (a.get("name") or a.get("property") or "").lower()
            if name in ("robots", "googlebot"):
                self.robots.append(a.get("content", "").lower())
            elif name in ("og:image", "twitter:image") and a.get("content"):
                self.assets.append(("תמונת שיתוף", a["content"]))
        elif tag == "link":
            rels = set(a.get("rel", "").lower().split())
            href = a.get("href")
            if not href:
                return
            if "canonical" in rels:
                self.canonical = href
            elif "alternate" in rels and a.get("hreflang"):
                self.links.append(href)
            elif "alternate" in rels:
                self.assets.append(("קובץ", href))
            elif rels & self.ASSET_LINK_RELS:
                kind = "עיצוב (CSS)" if "stylesheet" in rels else "קובץ"
                self.assets.append((kind, href))
        elif tag == "script" and a.get("src"):
            self.assets.append(("סקריפט", a["src"]))
        elif tag in ("img", "source"):
            if a.get("src"):
                self.assets.append(("תמונה", a["src"]))
            for part in (a.get("srcset") or "").split(","):
                part = part.strip().split(" ")[0]
                if part:
                    self.assets.append(("תמונה", part))
        elif tag == "a" and a.get("href"):
            self.links.append(a["href"])

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


def classify(base, raw):
    """Return ('internal', canonical_url) / ('external', url) / (None, None)."""
    raw = (raw or "").strip()
    if not raw or raw.startswith(("#", "mailto:", "tel:", "javascript:", "data:", "sms:")):
        return None, None
    url = urllib.parse.urljoin(base, raw)
    p = urllib.parse.urlsplit(url)
    if p.scheme not in ("http", "https"):
        return None, None
    if p.netloc.lower() in HOSTS:
        path = p.path or "/"
        if path.startswith(SKIP_INTERNAL_PREFIXES):
            return None, None
        return "internal", SITE + path
    return "external", urllib.parse.urlunsplit((p.scheme, p.netloc, p.path or "/", p.query, ""))


def domain_skipped(url):
    host = urllib.parse.urlsplit(url).netloc.lower().split(":")[0]
    return any(host == d or host.endswith("." + d) for d in SKIP_EXTERNAL_DOMAINS)


# ---------------------------------------------------------------- checks
def check_core():
    r = fetch(SITE + "/robots.txt")
    if not r.ok:
        add(errors, "קובץ מערכת", SITE + "/robots.txt", describe(r))
    elif "sitemap:" not in r.text().lower():
        add(errors, "קובץ מערכת", SITE + "/robots.txt", "חסרה בו השורה Sitemap")
    elif re.search(r"(?im)^\s*disallow:\s*/\s*$", r.text()):
        add(errors, "קובץ מערכת", SITE + "/robots.txt", "חוסם את כל האתר מגוגל (Disallow: /)")

    r = fetch(SITE + "/llms.txt")
    if not r.ok:
        add(errors, "קובץ מערכת", SITE + "/llms.txt", describe(r))
    elif len(r.body) < 200:
        add(errors, "קובץ מערכת", SITE + "/llms.txt", "הקובץ כמעט ריק")

    r = fetch(SITE + "/sitemap.xml")
    if not r.ok:
        add(errors, "קובץ מערכת", SITE + "/sitemap.xml", describe(r))
        return []
    try:
        root = ET.fromstring(r.body)
    except ET.ParseError as e:
        add(errors, "קובץ מערכת", SITE + "/sitemap.xml", f"XML לא תקין: {e}")
        return []
    urls = [el.text.strip() for el in root.iter() if el.tag.endswith("loc") and el.text]
    if not urls:
        add(errors, "קובץ מערכת", SITE + "/sitemap.xml", "אין בו אף עמוד")
    if os.path.exists("sitemap.xml"):
        try:
            repo = ET.parse("sitemap.xml").getroot()
            expected = sum(1 for el in repo.iter() if el.tag.endswith("loc"))
            if expected and expected != len(urls):
                add(warnings, "sitemap", SITE + "/sitemap.xml",
                    f"באתר החי יש {len(urls)} עמודים וב-GitHub יש {expected}. "
                    "אם העדכון עלה הרגע, זה כנראה רק עיכוב של המטמון")
        except ET.ParseError:
            pass
    return urls


def check_page(url):
    r = fetch(url, retry_404=True)
    out = {"url": url, "res": r, "parser": None}
    if r.ok and "html" in (r.header("Content-Type") or "html"):
        p = PageParser()
        try:
            p.feed(r.text())
        except Exception:
            pass
        out["parser"] = p
    return out


def check_url(url, timeout=25):
    return url, fetch(url, timeout=timeout, retry_404=True)


def check_external(url):
    r = fetch(url, method="HEAD", timeout=15, retries=1)
    if r.error is not None or r.status in (400, 403, 405, 429, 500, 501, 502, 503):
        r = fetch(url, timeout=15, retries=1, max_bytes=20_000)
    return url, r


def check_app(home_html):
    """The app's own scripts: the ones the page loads via supabase-data.js."""
    m = re.search(r'src="(/supabase-data\.js[^"]*)"', home_html)
    if not m:
        add(errors, "סקריפט של האתר", SITE + "/", "דף הבית לא טוען את supabase-data.js")
        return
    loader = SITE + m.group(1)
    r = fetch(loader)
    if not r.ok:
        add(errors, "סקריפט של האתר", loader, describe(r))
        return
    code = r.text()
    scripts = []
    for name in ("JSX_SCRIPTS", "PLAIN_SCRIPTS"):
        block = re.search(name + r"\s*=\s*\[(.*?)\]", code, re.S)
        if block:
            scripts += re.findall(r"""['"](/[^'"]+)['"]""", block.group(1))
    if not scripts:
        add(errors, "סקריפט של האתר", loader, "לא נמצאה רשימת הסקריפטים (JSX_SCRIPTS)")
    others = re.findall(r'src="(/[^"]+\.js[^"]*)"', home_html)
    all_scripts = [m.group(1)] + scripts + [s for s in others if not s.startswith("/supabase-data.js")]
    with open("jsx_urls.txt", "w") as f:
        for s in dict.fromkeys(all_scripts):
            f.write(to_fetch_url(SITE + s) + "\n")
    for s in scripts:
        rr = fetch(SITE + s)
        if not rr.ok:
            add(errors, "סקריפט של האתר", SITE + s, describe(rr), [loader])
    stats["app_scripts"] = len(scripts) + 1

    if SKIP_SUPABASE:
        return
    su = re.search(r"SUPABASE_URL\s*=\s*['\"]([^'\"]+)['\"]", code)
    sk = re.search(r"SUPABASE_KEY\s*=\s*['\"]([^'\"]+)['\"]", code)
    if not (su and sk):
        add(errors, "מסד הנתונים (Supabase)", loader, "לא נמצאו פרטי החיבור ל-Supabase")
        return
    api = su.group(1).rstrip("/") + "/rest/v1/places?select=slug&limit=1"
    rr = fetch(api, headers={"apikey": sk.group(1), "Authorization": "Bearer " + sk.group(1)})
    try:
        rows = json.loads(rr.text()) if rr.ok else None
    except ValueError:
        rows = None
    if not rr.ok or not isinstance(rows, list) or not rows:
        detail = describe(rr) if not rr.ok else "התשובה ריקה, האתר לא יציג מקומות"
        add(errors, "מסד הנתונים (Supabase)", su.group(1), detail)


def check_cdn(home_html):
    """Libraries from other sites that the app cannot work without."""
    urls = re.findall(r'<script[^>]+src="(https://[^"]+)"', home_html)
    urls += re.findall(r'<link[^>]+href="(https://fonts\.googleapis\.com/css2[^"]+)"', home_html)
    urls = [u for u in dict.fromkeys(urls) if "googletagmanager" not in u]
    for u in urls:
        r = fetch(u, retries=3)
        if not r.ok:
            add(errors, "ספרייה חיצונית קריטית", u, describe(r), [SITE + "/"])
    stats["cdn"] = len(urls)


# ---------------------------------------------------------------- report
def write_summary(elapsed):
    lines = ['<div dir="rtl">', "", "# בדיקת תקינות האתר", ""]
    if errors:
        lines.append(f"## ❌ נמצאו {len(errors)} בעיות שצריך לתקן")
    else:
        lines.append("## ✅ הכל תקין")
    lines += ["", (f"נבדקו {stats.get('pages', 0)} עמודים, {stats.get('assets', 0)} קבצים "
                   f"(תמונות, סקריפטים, עיצוב), {stats.get('internal_links', 0)} קישורים פנימיים"
                   + (f" ו-{stats.get('external', 0)} קישורים לאתרים חיצוניים" if CHECK_EXTERNAL else "")
                   + f". זמן: {elapsed:.0f} שניות."), ""]

    def table(items, title):
        if not items:
            return
        lines.extend([f"### {title}", "", "| מה | כתובת | פרט | מופיע ב |", "|---|---|---|---|"])
        for it in items[:60]:
            refs = "<br>".join(it["refs"])
            if it["nrefs"] > len(it["refs"]):
                refs += f"<br>ועוד {it['nrefs'] - len(it['refs'])}"
            lines.append(f"| {it['category']} | {it['url']} | {it['detail']} | {refs} |")
        if len(items) > 60:
            lines.append(f"| | ועוד {len(items) - 60} | | |")
        lines.append("")

    table(errors, "בעיות")
    table(warnings, "אזהרות (לא דחוף)")
    unknown = stats.get("external_unknown", [])
    if unknown:
        lines += ["<details><summary>אתרים חיצוניים שלא ניתן היה לאמת "
                  f"({len(unknown)}): בדרך כלל חוסמים בדיקות אוטומטיות, לא בהכרח שבורים</summary>", ""]
        lines += [f"- {u} ({d})" for u, d in unknown[:80]]
        lines += ["", "</details>", ""]
    lines.append("</div>")
    text = "\n".join(lines)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)


def main():
    start = time.time()
    sitemap_urls = check_core()
    stats["pages"] = len(sitemap_urls)

    # 1. Every page in the sitemap.
    asset_refs, link_refs, ext_refs = {}, {}, {}
    versions = {}  # supabase-data.js / styles.css ?v= -> pages
    home_html = ""
    cf_blocked = []
    with cf.ThreadPoolExecutor(WORKERS) as pool:
        for out in pool.map(check_page, sitemap_urls):
            url, r, p = out["url"], out["res"], out["parser"]
            if not r.ok and r.cloudflare_challenge():
                cf_blocked.append(url)
                continue
            if not r.ok:
                add(errors, "עמוד לא עולה", url, describe(r))
                continue
            if r.final_url.rstrip("/") != to_fetch_url(url).rstrip("/"):
                add(warnings, "הפניה", url, f"מפנה ל-{r.final_url} (ב-sitemap עדיף הכתובת הסופית)")
            if url.rstrip("/") == SITE:
                home_html = r.text()
            if p is None:
                continue
            robots = " ".join(p.robots) + " " + r.header("X-Robots-Tag").lower()
            if "noindex" in robots:
                add(errors, "עמוד מוסתר מגוגל (noindex)", url, "העמוד ב-sitemap אבל מסומן לא לאינדקס")
            if not p.title.strip():
                add(errors, "עמוד בלי כותרת", url, "חסר <title>")
            if p.canonical:
                kind, canon = classify(url, p.canonical)
                if kind == "internal" and canon.rstrip("/") != url.rstrip("/"):
                    add(warnings, "canonical", url, f"ה-canonical מצביע ל-{canon}")
            for kind, raw in p.assets:
                where, target = classify(url, raw)
                if where == "internal":
                    asset_refs.setdefault(target, [kind, set()])[1].add(url)
                    m = re.search(r"/(supabase-data\.js|styles\.css)\?v=([\w.-]+)", raw)
                    if m:
                        versions.setdefault(m.group(1), {}).setdefault(m.group(2), set()).add(url)
            for raw in p.links:
                where, target = classify(url, raw)
                if where == "internal":
                    link_refs.setdefault(target, set()).add(url)
                elif where == "external" and not domain_skipped(target):
                    ext_refs.setdefault(target, set()).add(url)

    # If Cloudflare is challenging the check itself, say that once instead of
    # reporting hundreds of "broken" pages that visitors can open just fine.
    if cf_blocked and len(cf_blocked) > len(sitemap_urls) / 2:
        add(errors, "Cloudflare חוסם את הבדיקה", SITE,
            f"{len(cf_blocked)} מתוך {len(sitemap_urls)} עמודים החזירו אתגר של Cloudflare. "
            "האתר כנראה תקין למבקרים, אבל צריך לאפשר את הבדיקה ב-Cloudflare (Security, WAF)")
        for e in errors[:10]:
            print(f"::error title={e['category']}::{e['url']} ({e['detail']})")
        write_summary(time.time() - start)
        sys.exit(1)
    for url in cf_blocked:
        add(errors, "עמוד לא עולה", url, "HTTP 403 (Cloudflare חסם את הבקשה)")

    # 2. Images, scripts, styles referenced by the pages.
    stats["assets"] = len(asset_refs)
    with cf.ThreadPoolExecutor(WORKERS) as pool:
        for target, r in pool.map(check_url, list(asset_refs)):
            kind, refs = asset_refs[target]
            if not r.ok:
                add(errors, f"קובץ חסר ({kind})", target, describe(r), refs)

    # 3. Internal links to pages that are not in the sitemap.
    in_sitemap = {u.rstrip("/") for u in sitemap_urls}
    extra = [u for u in link_refs if u.rstrip("/") not in in_sitemap and u not in asset_refs]
    stats["internal_links"] = len(link_refs)
    with cf.ThreadPoolExecutor(WORKERS) as pool:
        for target, r in pool.map(check_url, extra):
            if not r.ok:
                add(errors, "קישור פנימי שבור", target, describe(r), link_refs[target])

    # 4. Mixed cache versions (the "?v=" trap from CLAUDE.md).
    for fname, by_version in versions.items():
        if len(by_version) > 1:
            newest = max(by_version, key=lambda v: len(by_version[v]))
            for v, pages in by_version.items():
                if v != newest:
                    add(warnings, "גרסת קובץ", f"/{fname}?v={v}",
                        f"{len(pages)} עמודים טוענים גרסה ישנה (רוב האתר טוען ?v={newest})", pages)

    # 5. The app itself: its scripts, its data, its libraries.
    if not home_html:
        home_html = fetch(SITE + "/").text()
    check_app(home_html)
    check_cdn(home_html)

    # 6. External links (weekly).
    if CHECK_EXTERNAL:
        stats["external"] = len(ext_refs)
        unknown = []
        with cf.ThreadPoolExecutor(WORKERS) as pool:
            for target, r in pool.map(check_external, list(ext_refs)):
                if r.ok or (r.status and 300 <= r.status < 400):
                    continue
                broken = r.status in (404, 410) or (
                    r.error is not None and isinstance(getattr(r.error, "reason", r.error),
                                                       (socket.gaierror, ssl.SSLCertVerificationError)))
                if broken:
                    add(errors, "קישור חיצוני שבור", target,
                        describe(r) + ". ייתכן שהעסק סגר או שינה כתובת", ext_refs[target])
                else:
                    unknown.append((target, describe(r)))
        stats["external_unknown"] = sorted(unknown)

    for e in errors[:10]:
        print(f"::error title={e['category']}::{e['url']} ({e['detail']})")
    write_summary(time.time() - start)
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
