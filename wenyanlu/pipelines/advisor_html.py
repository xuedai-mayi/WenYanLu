"""Generate a portable advisor report from a name or confirmed OpenAlex ID."""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from wenyanlu.adapters import openalex_profile as online
from wenyanlu.pipelines.paper_profile import PROJECT, prepare_profile, render


def choose(labels: list[str]) -> int:
    for number, label in enumerate(labels, start=1):
        print(f"{number:2}. {label}")
    selection = input("请核对机构和作者资料，输入对应序号（回车取消）：").strip()
    if not selection.isascii() or not selection.isdecimal() or not 1 <= int(selection) <= len(labels):
        raise ValueError("未选定导师。")
    return int(selection) - 1


def lookup(name: str, online_only: bool, confirmed_id: str, limit: int) -> dict:
    if confirmed_id:
        author = online.fetch(f"authors/{confirmed_id}")
        if author["id"].rsplit("/", 1)[-1] != confirmed_id:
            raise ValueError("OpenAlex 返回的作者与指定 ID 不一致。")
        return online.bibliography(author, limit)
    if not online_only:
        from wenyanlu.directory import local_candidates

        matches = local_candidates(name)
        if matches:
            i = 0 if len(matches) == 1 else choose([match.label for match in matches])
            return matches[i].bibliography(limit)

    authors = online.search(name)
    if not authors:
        raise ValueError("没有检索到作者。可尝试论文上的拼音、英文署名或 --openalex-id。")
    labels = [f"{a['display_name']} · {online.institution(a)} · 索引作品 {a.get('works_count', 0)} 项 · {a['id']}" for a in authors]
    return online.bibliography(authors[choose(labels)], limit)


def save_html(profile: dict, output: Path) -> None:
    document = render(profile)
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=output.parent, mode="w", encoding="utf-8", delete=False) as tmp:
        temp_path = Path(tmp.name)
    try:
        temp_path.write_text(document, encoding="utf-8")
        os.replace(temp_path, output)
    finally:
        temp_path.unlink(missing_ok=True)


def main(agent_mode: bool = False) -> None:
    from wenyanlu.models import PROVIDERS

    parser = argparse.ArgumentParser(description="问研录 · 输入导师姓名，生成可离线查看的 HTML 报告")
    parser.add_argument("name", nargs="?", help="中文名或论文署名")
    parser.add_argument("--school", help="按学校及姓名共同定位导师")
    parser.add_argument("--online", action="store_true", help="跳过本地已整理的书目")
    parser.add_argument("--openalex-id", default="", help="直接使用已核实的 OpenAlex 作者 ID")
    parser.add_argument("--limit", type=int, default=500, help="最多检查多少项在线作品（默认 500）")
    parser.add_argument("--output", type=Path, help="报告的 .html 输出路径")
    parser.add_argument("--provider", choices=["offline", *PROVIDERS], help="本次调研使用的模型服务")
    parser.add_argument("--model", help="模型服务中已开通的模型 ID")
    parser.add_argument("--lookup-theses", action="store_true", help="在基础报告的师生关系问答中联网查询学位论文登记")
    parser.add_argument("--focus", help="希望 Agent 重点调研的问题")
    parser.add_argument("--list-providers", action="store_true", help="查看可接入的服务、密钥变量和模型设置")
    parser.add_argument("--scholar-profile", help="已核实的 Google Scholar 导师主页链接")
    parser.add_argument("--scholar-html", type=Path, help="导入 Google Scholar 导师主页 HTML")
    parser.add_argument("--no-scholar-fetch", action="store_true", help="仅使用导入的 Scholar 记录")
    args = parser.parse_args()
    if args.list_providers:
        print("offline · 本地书目统计")
        for name, spec in PROVIDERS.items():
            print(f"{name} · {spec.key_env} · {spec.prefix}_MODEL · {spec.default_model or '自行指定模型'}")
        return
    agent_mode = agent_mode or any([args.provider, args.model, args.focus, args.lookup_theses])
    provider = "offline"
    if agent_mode:
        if (PROJECT / ".env").is_file():
            try:
                from dotenv import load_dotenv
            except ImportError:
                parser.error("读取项目 .env 需要 python-dotenv，请使用项目 .venv 或安装该依赖。")
            load_dotenv(PROJECT / ".env", override=False, interpolate=False)
        provider = args.provider or os.getenv("WENYANLU_PROVIDER") or "offline"
        if provider != "offline" and provider not in PROVIDERS:
            parser.error("未知的 WENYANLU_PROVIDER，可用 --list-providers 查看。")
        if provider == "offline" and args.model:
            parser.error("使用 --model 时，请选择模型服务，例如 --provider deepseek。")
    confirmed_id = args.openalex_id.strip().upper()
    if confirmed_id and not re.fullmatch(r"A[0-9]+", confirmed_id):
        parser.error("OpenAlex 作者 ID 格式应为 A 加数字")
    if args.limit < 1:
        parser.error("--limit 至少为 1")
    if args.output and args.output.suffix.lower() != ".html":
        parser.error("--output 请指定 .html 文件")
    try:
        name = args.name or ("" if confirmed_id else input("问研录 · 导师姓名："))
        if not confirmed_id and not name.strip():
            raise ValueError("请输入导师姓名。")
        if args.school:
            from wenyanlu.directory import candidates

            if not name.strip():
                raise ValueError("按学校检索时请同时填写导师姓名。")
            found = candidates(args.school, name, online_only=args.online)
            if confirmed_id:
                found = [c for c in found if c.author_id == confirmed_id]
                if not found:
                    raise ValueError("指定作者 ID 与该学校、姓名检索结果不符。")
            selected = 0 if len(found) == 1 and (found[0].local or confirmed_id) else choose([c.label for c in found])
            raw = found[selected].bibliography(args.limit)
        else:
            raw = lookup(name.strip(), args.online, confirmed_id, args.limit)
        profile = prepare_profile(raw, scholar_online=not args.no_scholar_fetch, scholar_profile=args.scholar_profile,
                                  scholar_html=args.scholar_html.read_bytes() if args.scholar_html else None)
        if agent_mode:
            from wenyanlu.agent import DEFAULT_FOCUS, run

            profile["agent"] = run(profile, provider, args.model, args.focus or DEFAULT_FOCUS,
                                   lookup_theses=args.lookup_theses)
        advisor = profile["advisor"]
        label = re.sub(r'[^\w.-]+', "_", advisor["name"]).strip(".") or "导师"
        identifier = re.sub(r"[^\w-]", "", advisor.get("openalex_id") or "")
        suffix = "Agent报告.html" if agent_mode else "导师报告.html"
        filename = "-".join(filter(None, [label, identifier, suffix]))
        output = args.output or PROJECT / "outputs" / filename
        save_html(profile, output)
    except EOFError:
        parser.exit(2, "未确认导师。如需非交互运行，请提供已核实的 --openalex-id。\n")
    except (ValueError, KeyError, OSError) as exc:
        parser.exit(2, f"生成失败：{exc}\n")
    if agent_mode and profile["agent"]["status"] == "fallback":
        print(f"AI 解读未完成，已生成基础报告。{profile['agent']['error']}", file=sys.stderr)
    print(f"{advisor['name']} · {advisor['institution']} · {len(profile['works'])} 篇论文\n{output.resolve()}")
    if agent_mode and profile["agent"]["status"] == "fallback":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
