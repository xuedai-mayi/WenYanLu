"""Resolve a school and a name before reading an advisor's bibliography."""
from __future__ import annotations

import json
from dataclasses import dataclass

from wenyanlu.adapters import openalex_profile as online
from wenyanlu.pipelines.paper_profile import PROJECT, author_key
from wenyanlu.resolve.schools import ORG_ALIAS


def school_key(school: str) -> str:
    return author_key(ORG_ALIAS.get(school.strip(), school))


def local_school_match(school: str, institution: str) -> bool:
    if school_key(school) == school_key(institution):
        return True
    # A curated institution may include the faculty after its university name.
    names = [school, *(alias for alias in ORG_ALIAS if school_key(alias) == school_key(school))]
    for name in names:
        if institution.startswith(name):
            suffix = institution[len(name):].strip()
            if suffix.endswith(("学院", "系", "实验室", "研究院", "中心")) and "大学" not in suffix:
                # Require the prefix to identify a university, not a city or short alias.
                if name.endswith(("大学", "学院")):
                    return True
    return False


@dataclass
class Candidate:
    name: str
    institution: str
    author_id: str
    data: dict
    local: bool

    @property
    def label(self) -> str:
        if self.local:
            return f"{self.name} · {self.institution} · 本地书目"
        return f"{self.name} · {self.institution} · 索引作品 {self.data.get('works_count', 0)} 项 · {self.author_id}"

    def bibliography(self, limit: int) -> dict:
        return self.data if self.local else online.bibliography(self.data, limit)


def local_candidates(name: str, school: str = "") -> list[Candidate]:
    matches = []
    for path in sorted((PROJECT / "bibliographies").glob("*.json")):
        book = json.loads(path.read_text(encoding="utf-8"))
        a = book["advisor"]
        names = [a["name"], a.get("latin_name", ""), *a.get("aliases", [])]
        if any(author_key(name) == author_key(alias) for alias in names if alias):
            if not school or local_school_match(school, a["institution"]):
                matches.append(Candidate(a["name"], a["institution"], a.get("openalex_id", ""), book, True))
    return matches


def candidates(school: str, name: str, *, online_only: bool = False) -> list[Candidate]:
    school, name = school.strip(), name.strip()
    if not school or not name:
        raise ValueError("请填写学校和导师姓名。")
    if not online_only:
        local = local_candidates(name, school)
        if local:
            return local
    institutions = online.fetch("institutions", search=ORG_ALIAS.get(school, school), per_page=20)["results"]
    ids = set()
    for inst in institutions:
        names = [inst["display_name"], *(inst.get("display_name_alternatives") or []),
                 *(inst.get("display_name_acronyms") or [])]
        if any(school_key(alias) == school_key(school) for alias in names):
            ids.add(inst["id"].rsplit("/", 1)[-1])
    if not ids:
        raise ValueError("未能核对这所学校，请使用学校中文全称或官方英文名重试。")
    result = []
    for a in online.search(name, tuple(sorted(ids))):
        affiliations = a.get("last_known_institutions") or []
        if any((i.get("id") or "").rsplit("/", 1)[-1] in ids for i in affiliations):
            result.append(Candidate(a["display_name"], online.institution(a), a["id"].rsplit("/", 1)[-1], a, False))
    if not result:
        raise ValueError("该校未查到符合姓名的作者记录，可尝试导师发表论文时使用的英文署名。")
    return result
