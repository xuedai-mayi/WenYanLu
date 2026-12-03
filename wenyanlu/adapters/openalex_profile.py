"""Retrieve OpenAlex records for the standalone HTML report."""
from __future__ import annotations

import json
import os
import re
from datetime import date
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from wenyanlu.pipelines.paper_profile import normalize_doi, normalize_title


def fetch(path: str, **params) -> dict:
    key = os.environ.get("OPENALEX_API_KEY")
    if key:
        params["api_key"] = key
    req = Request("https://api.openalex.org/" + path + "?" + urlencode(params),
                  headers={"User-Agent": "WenYanLu/1.0", "Accept": "application/json"})
    try:
        with urlopen(req, timeout=30) as response:
            return json.load(response)
    except HTTPError as exc:
        if exc.code in (401, 403, 429):
            raise ValueError(f"OpenAlex 拒绝请求（HTTP {exc.code}），请检查 OPENALEX_API_KEY 或稍后重试。") from None
        raise ValueError(f"OpenAlex 请求失败（HTTP {exc.code}）。") from None
    except (URLError, TimeoutError) as exc:
        raise ValueError("无法连接 OpenAlex，请检查网络后重试。") from exc


def search(name: str, institution_ids: tuple[str, ...] = ()) -> list[dict]:
    queries = [name]
    if re.fullmatch(r"[\u3400-\u9fff]{2,}", name):
        try:
            from pypinyin import lazy_pinyin
        except ImportError:
            pass  # OpenAlex also indexes some Chinese bylines directly.
        else:
            surname, *given = lazy_pinyin(name)
            queries.extend([f"{''.join(given)} {surname}", f"{surname} {''.join(given)}"])
    found = {}
    filters = {"filter": "last_known_institutions.id:" + "|".join(institution_ids)} if institution_ids else {}
    for query in queries:
        for author in fetch("authors", search=query, per_page=10, **filters)["results"]:
            found.setdefault(author["id"], author)
    return list(found.values())


def institution(author: dict) -> str:
    names = [i["display_name"] for i in author.get("last_known_institutions") or [] if i.get("display_name")]
    return " / ".join(names) or "机构待核实"


def paper_record(work: dict, author_id: str, as_of: date) -> dict | None:
    location = work.get("primary_location") or {}
    source = location.get("source") or {}
    typ = {"journal": "期刊论文", "conference": "会议论文"}.get(source.get("type"))
    title = (work.get("title") or "").strip()
    if not typ or work.get("type") not in {"article", "review", "proceedings-article"} or not normalize_title(title):
        return None
    year = work.get("publication_year")
    if year is not None and not 1900 <= year <= as_of.year:
        return None

    byline = work.get("authorships") or []
    author_pos = next((i for i, row in enumerate(byline) if (row.get("author") or {}).get("id") == author_id), None)
    if author_pos is None:
        return None
    names = []
    identified_index = None
    partial = bool(work.get("is_authors_truncated"))
    for index, row in enumerate(byline):
        label = (row.get("author") or {}).get("display_name")
        if label:
            if index == author_pos:
                identified_index = len(names)
            names.append(label)
        else:
            partial = True
    if partial:
        names.append("等")
    doi = work.get("doi") or ""
    try:
        doi = normalize_doi(doi)
    except ValueError:
        doi = ""
    evidence = work["id"]
    return {
        "title": title, "typ": typ, "year": year, "venue": source.get("display_name") or "",
        "authors": names, "advisor_byline_index": identified_index,
        "position": author_pos + 1, "doi": doi, "url": evidence, "byline_evidence": evidence,
        "corresponding_evidence": evidence if byline[author_pos].get("is_corresponding") else "",
        "topic": (work.get("primary_topic") or {}).get("display_name"), "sources": "OpenAlex",
    }


def bibliography(author: dict, limit: int) -> dict:
    as_of = date.today()
    author_id = author["id"]
    short_id = author_id.rsplit("/", 1)[-1]
    paging = {"cursor": "*"} if limit > 10000 else {"page": 1}
    page_size = min(100, limit)
    scanned = 0
    records = []
    while scanned < limit:
        page = fetch("works", filter=f"author.id:{short_id}", sort="publication_date:desc",
                     per_page=page_size, **paging)
        total = page["meta"]["count"]
        rows = page["results"][:limit - scanned]
        for row in rows:
            paper = paper_record(row, author_id, as_of)
            if paper:
                records.append(paper)
        scanned += len(rows)
        if not rows or scanned >= total:
            break
        if "page" in paging:
            paging["page"] += 1
        elif page["meta"].get("next_cursor"):
            paging["cursor"] = page["meta"]["next_cursor"]
        else:
            break
    return {
        "advisor": {
            "name": author["display_name"], "institution": institution(author), "openalex_id": short_id,
            "orcid": (author.get("orcid") or "").rsplit("/", 1)[-1],
            "coverage_note": f"OpenAlex 共索引 {total} 项作品，本次从新到旧检查 {scanned} 项。"
                             "收录可核对作者 ID 及期刊或会议来源的论文，研究方向采用 OpenAlex 主主题。",
        },
        "as_of": as_of.isoformat(),
        "topics": list(dict.fromkeys(w["topic"] for w in records if w["topic"])),
        "works": records,
    }
