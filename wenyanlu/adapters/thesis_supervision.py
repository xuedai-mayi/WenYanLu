"""Find deposited theses whose supervisor is identified by the advisor's ORCID."""
from __future__ import annotations

import json
import re
from urllib.parse import urlencode
from urllib.request import urlopen


def supervision_records(advisor: dict) -> tuple[list[dict], str]:
    orcid = (advisor.get("orcid") or "").rstrip("/").rsplit("/", 1)[-1].upper()
    if not re.fullmatch(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]", orcid):
        return [], "当前导师缺少 ORCID，未查询 DataCite。"
    query = (f'contributors.nameIdentifiers.nameIdentifier:"https://orcid.org/{orcid}" AND '
             'contributors.contributorType:Supervisor AND types.resourceTypeGeneral:Dissertation')
    url = "https://api.datacite.org/dois?" + urlencode({"query": query, "page[size]": 100})
    try:
        with urlopen(url, timeout=5) as response:
            payload = json.load(response)
        rows = payload["data"]
        if not isinstance(rows, list):
            raise ValueError("missing results")
    except (OSError, ValueError, KeyError):
        return [], "DataCite 查询未完成，本次使用书目中的证据。"

    records = []
    for row in rows:
        data = row["attributes"]
        types = data.get("types") or {}
        if types.get("resourceTypeGeneral") != "Dissertation":
            continue
        # An index hit can match the role and identifier on different contributors.
        supervisors = [person for person in data.get("contributors") or []
                       if person.get("contributorType") == "Supervisor"]
        if not any(identifier.get("nameIdentifierScheme", "").upper() == "ORCID"
                   and identifier.get("nameIdentifier", "").rstrip("/").rsplit("/", 1)[-1].upper() == orcid
                   for person in supervisors for identifier in person.get("nameIdentifiers") or []):
            continue
        creators = data.get("creators") or []
        if len(creators) != 1 or creators[0].get("nameType") == "Organizational":
            continue
        person = creators[0]
        name = " ".join(filter(None, [person.get("givenName"), person.get("familyName")])) or person.get("name")
        doi = data.get("doi") or ""
        if not name or not re.fullmatch(r"10\.\d{4,9}/\S+", doi):
            continue
        subtype = types.get("resourceType") or ""
        degree = ""
        if re.search(r"博士(?!后)|\bdoctoral\b|doctor of philosophy|\bph\.?\s?d\b", subtype, re.I):
            degree = "博士"
        elif re.search(r"硕士|master", subtype, re.I):
            degree = "硕士"
        title = next((t["title"] for t in data.get("titles") or [] if t.get("title")), doi)
        records.append({
            "student": name, "byline": name, "aliases": [person["name"]] if person.get("name") else [],
            "degree": degree, "title": f"{name} · {degree or '学位阶段待核'}指导记录",
            "period": str(data.get("publicationYear") or ""),
            "detail": f"《{title}》登记作者为 {name}，导师字段列有{advisor['name']}。"
                      + ("登记包含多位导师，未区分主导师和共同导师。" if len(supervisors) > 1 else ""),
            "sources": [{"label": "学位论文登记 · 作者与导师字段", "url": f"https://api.datacite.org/dois/{doi}"}],
        })
    return records, f"DataCite 本次检查 {len(rows)} 条学位论文登记（上限 100 条），匹配导师与论文作者的记录 {len(records)} 条。"
