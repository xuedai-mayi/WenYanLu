"""Cross-check a public Google Scholar profile against independently sourced bylines."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen

from wenyanlu.pipelines.paper_profile import normalize_title
from wenyanlu.resolve.schools import ORG_ALIAS


BASE = "https://scholar.google.com/citations"
ID = re.compile(r"[A-Za-z0-9_-]{6,32}")
LIMIT = 5 * 1024 * 1024


class ScholarUnavailable(ValueError):
    pass


def query(**params):
    try:
        with urlopen(BASE + "?" + urlencode({"hl": "en", **params}), timeout=10) as response:
            final = urlsplit(response.geturl())
            if final.hostname == "accounts.google.com":
                raise ScholarUnavailable("Google Scholar 返回了登录页，本次未能读取学者记录。")
            if final.path.startswith("/sorry/"):
                raise ScholarUnavailable("Google Scholar 要求浏览器验证，本次未能读取学者记录。")
            data = response.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise ScholarUnavailable("Google Scholar 页面过大。")
        return data
    except HTTPError as exc:
        exc.close()
        if exc.code == 429:
            raise ScholarUnavailable("Google Scholar 请求受到限流，请稍后再试或导入已保存的主页。") from exc
        raise ScholarUnavailable(f"Google Scholar 返回 HTTP {exc.code}，本次请求未能读取学者记录。") from exc
    except (URLError, OSError) as exc:
        raise ScholarUnavailable("暂时无法读取 Google Scholar，可导入已保存的导师主页。") from exc


def soup(html):
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        raise ScholarUnavailable("解析 Google Scholar 主页需要 beautifulsoup4。") from None
    page = BeautifulSoup(html, "html.parser")
    if page.select_one('form[action*="/signin/"], form[action*="ServiceLogin"], input#identifierId'):
        raise ScholarUnavailable("Google Scholar 返回了登录页，本次未能读取学者记录。")
    if page.select_one('form#captcha-form, #gs_captcha_ccl, form[action*="/sorry/"]'):
        raise ScholarUnavailable("Google Scholar 要求浏览器验证，本次未能读取学者记录。")
    return page


def user_id(url):
    if ID.fullmatch(url):
        return url
    parts = urlsplit(url)
    value = parse_qs(parts.query).get("user", [""])[0]
    if (parts.scheme == "https" and parts.hostname and re.fullmatch(r"scholar\.google\.(?:com|[a-z]{2}|com\.[a-z]{2}|co\.[a-z]{2})", parts.hostname)
            and parts.path == "/citations" and ID.fullmatch(value)):
        return value
    raise ScholarUnavailable("请提供 Google Scholar 导师主页链接（含 user 参数）。")


def name_matches(text, advisor):
    variants = [advisor["name"], advisor.get("latin_name", ""), *advisor.get("aliases", [])]
    labels = [text, *re.split(r"[()（）/|]", text)]
    return any(normalize_title(a) == normalize_title(b) for a in variants if a for b in labels)


def school_matches(text, advisor):
    institution = advisor["institution"]
    schools = [s.strip() for s in institution.split(" / ") if s.strip()]
    schools.extend(english for cn, english in ORG_ALIAS.items() if institution.startswith(cn) and len(cn) > 2)
    segments = re.split(r"[,;，；|]|\s+(?:[–—]|at)\s+", text, flags=re.I)
    return any(normalize_title(s) == normalize_title(t) for s in schools for t in segments)


def discover(advisor):
    name = advisor.get("latin_name") or advisor["name"]
    page = soup(query(view_op="search_authors", mauthors=name))
    found = set()
    cards = page.select(".gsc_1usr")
    if not cards:
        raise ScholarUnavailable("Google Scholar 未返回可识别的作者候选记录。")
    for card in cards:
        a, org = card.select_one(".gs_ai_name a[href]"), card.select_one(".gs_ai_aff")
        if not a or not org or not name_matches(a.get_text(" ", strip=True), advisor):
            continue
        # Match a whole affiliation segment so similarly named universities stay distinct.
        if not school_matches(org.get_text(" ", strip=True), advisor):
            continue
        candidate = parse_qs(urlsplit(a["href"]).query).get("user", [""])[0]
        if ID.fullmatch(candidate):
            found.add(candidate)
    if not found:
        raise ScholarUnavailable("Google Scholar 返回的候选中，没有同时匹配导师姓名和学校的主页。")
    if len(found) > 1:
        raise ScholarUnavailable(f"Google Scholar 有 {len(found)} 个主页同时匹配导师姓名和学校，需确认作者身份。")
    return found.pop()


def article_page(html, advisor, expected):
    page = soup(html)
    name = page.select_one("#gsc_prf_in")
    if not name:
        raise ScholarUnavailable("未读到公开导师主页，可能需要浏览器验证。可导入已保存的主页。")
    if not name_matches(name.get_text(" ", strip=True), advisor):
        raise ScholarUnavailable("Scholar 主页署名与已选导师不符。")
    if not expected:
        affiliation = page.select_one("#gsc_prf_i .gsc_prf_il")
        if not affiliation or not school_matches(affiliation.get_text(" ", strip=True), advisor):
            raise ScholarUnavailable("导入主页的机构未能与导师学校对应。请核实后同时填写该主页链接。")
    rows = page.select("tr.gsc_a_tr")
    records = {}
    for row in rows:
        a, year = row.select_one("a.gsc_a_at[href]"), row.select_one(".gsc_a_y")
        if not a:
            continue
        params = parse_qs(urlsplit(a["href"]).query)
        cid = params.get("citation_for_view", [""])[0]
        if not re.fullmatch(r"[\w-]{6,32}:[\w-]+", cid, re.ASCII):
            continue
        uid = cid.split(":")[0]
        if expected and uid != expected:
            raise ScholarUnavailable("Scholar 论文记录属于不同的作者主页。")
        expected = uid
        y = year.get_text(strip=True) if year else ""
        if re.fullmatch(r"\d{4}", y):
            records[cid] = (normalize_title(a.get_text(" ", strip=True)), int(y))
    more = page.select_one("#gsc_bpf_more")
    return expected, records, bool(more and not more.has_attr("disabled")), len(rows)


def saved_listing(record, work_key, advisor):
    """Accept a dated Scholar listing only for the same work and an observed advisor byline."""
    if not isinstance(record, dict) or not isinstance(record.get("title"), str):
        return None
    if work_key != (normalize_title(record["title"]), record.get("year")) or not work_key[1]:
        return None
    authors = record.get("authors")
    if not isinstance(authors, list) or not all(isinstance(a, str) for a in authors):
        return None
    if not any(name_matches(a, advisor) for a in authors):
        return None
    try:
        url = record["url"]
        checked = date.fromisoformat(record["checked_on"])
        uid = user_id(url)
        params = parse_qs(urlsplit(url).query)
    except (KeyError, TypeError, ValueError):
        return None
    cid = params.get("citation_for_view", [""])[0]
    if params.get("view_op") != ["view_citation"] or not re.fullmatch(re.escape(uid) + r":[\w-]+", cid, re.ASCII):
        return None
    return {
        "article": BASE + "?" + urlencode({"view_op": "view_citation", "user": uid, "citation_for_view": cid}),
        "listing": BASE + "?" + urlencode({"hl": "en", "user": uid, "pagesize": 100}),
        "authors": authors, "checked_on": checked.isoformat(),
    }


def verify(profile, *, online=False, profile_url="", saved_html=None, demo=False):
    """Keep independently sourced bylines and annotate the subset corroborated by Scholar."""
    works = profile["works"]
    advisor = profile["advisor"]
    records = {}
    uid = ""
    note = ""
    status = "unavailable"
    if demo:
        note = "虚构示例没有真实的 Google Scholar 记录。"
    elif not online and not saved_html:
        note = "未导入 Google Scholar 导师主页。"
    else:
        try:
            if profile_url:
                uid = user_id(profile_url.strip())
            if not uid and not saved_html:
                uid = discover(advisor)
            start = 0
            while start < 500:
                paging = {"cstart": start} if start else {}
                html = saved_html if saved_html else query(user=uid, pagesize=100, **paging)
                page_uid, batch, more, count = article_page(html, advisor, uid)
                status = "partial" if more else "ready"
                uid = page_uid or uid
                previously_read = len(records)
                records.update(batch)
                start += count
                if saved_html:
                    note = "覆盖导入页面中可识别的论文记录。"
                    break
                if not more:
                    break
                if not count or len(records) == previously_read or start >= 500:
                    note = "仅覆盖本次成功读取的主页记录。"
                    break
        except ScholarUnavailable as exc:
            note = str(exc)

    index = defaultdict(list)
    for cid, key in records.items():
        index[key].append(cid)
    keys = [(normalize_title(w["title"]), w["year"]) for w in works]
    frequencies = Counter(keys)
    for w, key in zip(works, keys):
        snapshot = w.pop("scholar_listing", None)
        w.pop("scholar_listing_evidence", None)
        w.pop("scholar_article", None)
        w["network_verified"] = False
        source = w.get("byline_source") or ""
        independent = source and not (urlsplit(source).hostname or "").startswith("scholar.google.")
        w["network_byline"] = bool(w["byline_verified"] and independent)
        if not w["network_byline"]:
            w["coauthors"] = []
            continue
        if frequencies[key] != 1:
            continue
        evidence = saved_listing(snapshot, key, advisor)
        if evidence:
            w["scholar_listing_evidence"] = evidence
            w["scholar_article"] = evidence["article"]
            w["network_verified"] = True
        if len(index[key]) == 1:
            cid = index[key][0]
            w["scholar_article"] = BASE + "?" + urlencode({"view_op": "view_citation", "user": uid, "citation_for_view": cid})
            w["network_verified"] = True
    profile["scholar_network"] = {
        "profile_url": BASE + "?user=" + uid if uid and records else "",
        "records": len(records), "note": note, "status": status,
    }
