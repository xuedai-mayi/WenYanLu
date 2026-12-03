"""Render a portable academic profile from a local bibliography snapshot."""
from __future__ import annotations

import argparse
import json
import re
import unicodedata
from datetime import date
from pathlib import Path
from urllib.parse import unquote, urlsplit


PROJECT = Path.cwd()
PAPER_TYPES = {"期刊论文", "会议论文"}
UNCLASSIFIED = "待分类"
BYLINE_SEPARATOR = re.compile(r"[、，;；\n]+")
OMITTED_AUTHORS = re.compile(r"^(?:等人?|\.{3,}|…+|et\s+al\.?)$", re.I)
BYLINE_SUFFIX = re.compile(r"(?:,?\s+et\s+al\.?|,?\s*(?:\.{3,}|…+))$", re.I)


def normalize_doi(value: str) -> str:
    value = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value.strip(), flags=re.I)
    doi = unquote(value).lower()
    if doi and not re.fullmatch(r"10\.\d{4,9}/\S+", doi):
        raise ValueError(f"无效 DOI：{value}")
    return doi


def normalize_title(title: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", title).casefold() if c.isalnum())


def web_link(value: str) -> str:
    url = urlsplit(value)
    if value and (url.scheme not in {"http", "https"} or not url.hostname):
        raise ValueError(f"来源必须是 HTTP(S) 地址：{value}")
    return value


def author_key(name: str) -> str:
    """Fold spelling case and whitespace, keeping family and given name order."""
    return " ".join(unicodedata.normalize("NFKC", name).casefold().split())


def parse_byline(value: str | list[str] | None) -> tuple[list[str], bool]:
    """Separate named authors from markers indicating an abbreviated byline."""
    parts = BYLINE_SEPARATOR.split(value) if isinstance(value, str) else value or []
    names = []
    partial = False
    for part in parts:
        name = part.strip()
        if OMITTED_AUTHORS.fullmatch(name):
            partial = True
        elif name:
            name, omitted = BYLINE_SUFFIX.subn("", name)
            partial |= bool(omitted)
            if name:
                names.append(name)
    return names, partial


def prepare_mentoring(raw: dict, works: list[dict], aliases: dict) -> dict:
    """Check source links on each published education, training, or career record."""
    mentoring = {}
    reviewed = set()
    for group in ("supervision", "reported", "lineage", "training", "placements"):
        records = []
        for item in raw.get(group, []):
            title = item["title"].strip()
            detail = item["detail"].strip()
            sources = [
                {"label": source["label"].strip(), "url": web_link(source["url"].strip())}
                for source in item["sources"]
            ]
            if not title or not detail or not sources or any(not s["label"] or not s["url"] for s in sources):
                raise ValueError(f"培养记录须填写标题、说明和有名称的来源链接：{title}")
            if group in {"supervision", "reported"} and item.get("byline"):
                reviewed.add(author_key(item["byline"]))
            record = {"title": title, "detail": detail, "period": item.get("period", ""), "sources": sources}
            if group in {"supervision", "reported"}:
                record["student"] = item.get("student") or title.partition("·")[0].strip()
                record["byline"] = item.get("byline", "")
                record["degree"] = item.get("degree", "")
            if record.get("byline"):
                record["aliases"] = aliases.get(record["byline"], [])
            records.append(record)
        if records:
            mentoring[group] = records
    # Repeated first authorship selects names for follow-up, independently of the roster.
    first_author_works = {}
    for paper in works:
        name = paper.get("first_coauthor")
        if name and author_key(name) not in reviewed and paper["year"] and paper["byline_source"]:
            first_author_works.setdefault(name, []).append(paper)
    leads = []
    for name, papers in sorted(first_author_works.items(), key=lambda entry: -len(entry[1])):
        years = sorted({p["year"] for p in papers})
        if len(years) < 2:
            continue
        leads.append({
            "title": name, "student": name, "aliases": aliases.get(name, []), "period": "",
            "detail": f"书目中有 {len(papers)} 篇该署名列第一作者、导师参与的论文，署名年份为"
                      + "、".join(map(str, years)) + "。学位阶段和指导关系待查。",
            "sources": [{"label": p["title"], "url": p["byline_source"]} for p in papers],
        })
    if leads:
        mentoring["author_leads"] = leads
    return mentoring


def prepare_collaborators(raw: dict, works: list[dict]) -> dict:
    coauthors = {name for work in works for name in work["coauthors"]}
    profiles = {}
    for name, item in raw.items():
        if name not in coauthors:
            raise ValueError(f"合作者资料须使用已收录的署名：{name}")
        badge = item["badge"].strip()
        detail = item["detail"].strip()
        url = web_link(item["url"].strip())
        if not badge or not detail or not url:
            raise ValueError(f"合作者资料须填写身份标签、说明及来源：{name}")
        profiles[name] = {"badge": badge, "detail": detail, "url": url, "honor": item.get("honor", False)}
    return profiles


def enrich_coauthors(works: list[dict], known_advisor: set[str], aliases: dict) -> None:
    """Keep observed bylines distinct except for explicitly supplied aliases."""
    variants = {}
    for display_name, spellings in aliases.items():
        for spelling in [display_name, *spellings]:
            key = author_key(spelling)
            if key in variants and variants[key] != display_name:
                raise ValueError(f"合作者别名冲突：{spelling}")
            variants[key] = display_name

    labels = {}
    for work in works:
        byline, partial = parse_byline(work.get("authors"))
        named_positions = {i for i, name in enumerate(byline) if author_key(name) in known_advisor}
        if "advisor_byline_index" in work:
            index = work["advisor_byline_index"]
            named_positions = {index} if type(index) is int and 0 <= index < len(byline) else set()
        work.pop("first_coauthor", None)
        work["coauthors"] = []
        work["byline_verified"] = bool(named_positions)
        work["byline_partial"] = partial
        if not named_positions:
            continue
        distinct = {}
        for i, name in enumerate(byline):
            if i in named_positions:
                continue
            display = variants.get(author_key(name), name)
            key = author_key(display)
            labels.setdefault(key, display)
            distinct[key] = labels[key]
        work["coauthors"] = list(distinct.values())
        if not partial and 0 not in named_positions and distinct:
            work["first_coauthor"] = work["coauthors"][0]


def prepare_profile(raw: dict, *, scholar_online=False, scholar_profile="", scholar_html=None) -> dict:
    as_of = date.fromisoformat(raw["as_of"])
    advisor = dict(raw["advisor"])
    if not advisor.get("name", "").strip() or not advisor.get("institution", "").strip():
        raise ValueError("请填写导师姓名和机构")
    advisor["profile_url"] = web_link(advisor.get("profile_url", ""))
    advisor_names = {
        author_key(name)
        for name in [advisor["name"], advisor.get("latin_name", ""), *advisor.get("aliases", [])]
        if name
    }

    def byline_quality(paper: dict) -> tuple[bool, bool, bool, int]:
        names, partial = parse_byline(paper.get("authors"))
        verified = any(author_key(name) in advisor_names for name in names)
        return verified, bool(names) and not partial, bool(paper.get("byline_evidence")), len(names)

    topics = list(dict.fromkeys([*raw.get("topics", []), UNCLASSIFIED]))
    works = []
    by_doi = {}
    by_title = {}

    for item in raw["works"]:
        if item["typ"] not in PAPER_TYPES:
            continue
        paper = dict(item)
        title = paper["title"].strip()
        year = paper.get("year")
        if not normalize_title(title):
            raise ValueError("论文题名不能为空")
        if year is not None and (type(year) is not int or not 1900 <= year <= as_of.year):
            raise ValueError(f"无效发表年份：{title}")
        position = paper.get("position")
        if position is not None and (type(position) is not int or position < 1):
            raise ValueError(f"无效作者位次：{title}")
        doi = normalize_doi(paper.get("doi", ""))
        raw_authors = paper.get("authors")
        paper.update(
            title=title,
            doi=doi,
            year=year,
            url=web_link(paper.get("url", "")),
            authors="、".join(raw_authors) if isinstance(raw_authors, list) else raw_authors or "",
            byline_evidence=web_link(paper.get("byline_evidence", "")),
            corresponding_evidence=web_link(paper.get("corresponding_evidence", "")),
            topic=paper.get("topic") or UNCLASSIFIED,
        )
        paper["byline_source"] = paper["byline_evidence"] or paper["url"]
        if paper["topic"] not in topics:
            raise ValueError(f"未声明的研究方向：{paper['topic']}")
        title_key = (normalize_title(title), year, paper["typ"])
        matching = by_doi.get(doi) if doi else None
        if matching is None:
            candidates = by_title.get(title_key, [])
            compatible = [p for p in candidates if not doi or not p["doi"]]
            if len(compatible) == 1:
                matching = compatible[0]
        if matching is None:
            matching = paper
            by_title.setdefault(title_key, []).append(matching)
            works.append(matching)
        else:
            if byline_quality(paper) > byline_quality(matching):
                matching.pop("advisor_byline_index", None)
                if "advisor_byline_index" in paper:
                    matching["advisor_byline_index"] = paper["advisor_byline_index"]
                matching["authors"] = paper["authors"]
                matching["byline_evidence"] = paper["byline_evidence"]
                matching["byline_source"] = paper["byline_source"]
            for field, value in paper.items():
                if field in {"authors", "byline_evidence", "byline_source", "advisor_byline_index"}:
                    continue
                if value and (not matching.get(field) or matching[field] == UNCLASSIFIED):
                    matching[field] = value
        if doi:
            by_doi[doi] = matching

    works.sort(key=lambda work: (-(work["year"] or 0), work["title"].casefold()))
    topics = [topic for topic in topics if any(w["topic"] == topic for w in works)]
    enrich_coauthors(works, advisor_names, raw.get("coauthor_aliases", {}))
    profile = {
        "advisor": advisor, "as_of": as_of.isoformat(), "topics": topics, "works": works,
        "mentoring": prepare_mentoring(raw.get("mentoring", {}), works, raw.get("coauthor_aliases", {})),
        "collaborators": prepare_collaborators(raw.get("collaborators", {}), works),
    }
    from wenyanlu.adapters.scholar_network import verify

    verify(profile, online=scholar_online, profile_url=scholar_profile or advisor.get("scholar_profile", ""),
           saved_html=scholar_html, demo=raw.get("fictional_demo") is True)
    return profile


def render(profile: dict) -> str:
    data = json.dumps(profile, ensure_ascii=False).replace("<", "\\u003c")
    template = Path(__file__).with_name("paper_profile.html").read_text(encoding="utf-8")
    if template.count("__PROFILE_DATA__") != 1:
        raise ValueError("报告模板的数据占位符异常")
    return template.replace("__PROFILE_DATA__", data)


def main() -> None:
    parser = argparse.ArgumentParser(description="问研录 · 从本地书目生成可离线打开的导师论文画像")
    parser.add_argument("--bibliography", type=Path, required=True, help="本机书目 JSON 的路径")
    parser.add_argument("--output", type=Path, default=PROJECT / "outputs/导师论文画像.html")
    parser.add_argument("--scholar-html", type=Path, help="导入已保存的 Google Scholar 导师主页 HTML")
    args = parser.parse_args()
    if args.output.resolve() == args.bibliography.resolve():
        parser.error("输出路径不能覆盖书目")
    try:
        raw = json.loads(args.bibliography.read_text(encoding="utf-8"))
        profile = prepare_profile(raw, scholar_html=args.scholar_html.read_bytes() if args.scholar_html else None)
        document = render(profile)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(document, encoding="utf-8")
    except (KeyError, OSError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    print(f"已生成 {len(profile['works'])} 篇论文的画像：{args.output.resolve()}")


if __name__ == "__main__":
    main()
