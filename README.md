# 问研录 · WenYanLu

[English](README.en.md)

输入学校和导师姓名，核对作者身份后，问研录会生成一份可离线阅读的 HTML 报告。你可以按年份和研究方向筛选论文，点开合作者查看共同署名的论文，再沿来源链接核对记录。报告把已查证的指导关系与待核实线索分开展示。

## 安装与启动

需要 Python 3.10 或更新版本。在项目目录运行以下命令（macOS / Linux）。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
wenyanlu-ui
```

Windows 用户可用 `py -m venv .venv` 建立环境，在 PowerShell 中执行 `.\.venv\Scripts\Activate.ps1` 后运行相同的安装和启动命令。也可从 GitHub Releases 下载 wheel，在虚拟环境中用 `python -m pip install <wheel 文件路径>` 安装。

界面会在本机浏览器打开。输入学校和姓名后，先核对机构和作者 ID，再生成报告。网页生成的文件保存在启动目录的 `outputs/界面报告/`。关闭服务后仍可用浏览器打开报告。

## 选择资料来源

| 来源 | 使用方式 |
| --- | --- |
| OpenAlex | 按学校和姓名检索，或在命令行指定已核实的作者 ID。在线查询使用本机环境变量 `OPENALEX_API_KEY` 配置个人配额。 |
| 本地书目 | 将自己的 JSON 书目放入启动目录的 `bibliographies/`，按学校与署名匹配。也可用下方命令直接指定文件。 |
| Google Scholar | 在界面中填写已核实的公开主页，或导入自己保存的主页 HTML。报告标注署名核对状态和覆盖范围。 |
| DataCite | 根据导师 ORCID 查询学位论文登记中的指导关系，并提供记录链接。 |

本地书目顶层填写 `advisor`（含 `name`、`institution`）、`as_of`（YYYY-MM-DD）和 `works` 数组。论文使用 `title`、`typ`（期刊论文或会议论文），可添加 `year`、`authors`、`doi`、`topic` 和来源 `url`。使用 `topic` 时，在顶层 `topics` 数组中声明对应方向。用自己的书目离线生成报告：

```bash
wenyanlu-report --bibliography "/你的书目路径/书目.json" --output outputs/profile.html
```

## 调研 Agent

```bash
wenyanlu "导师的论文署名" --school "学校全称"
wenyanlu --list-providers
```

基础报告直接根据书目计算。需要 AI 解读时，可在网页的「API 接入」选择服务商、填写自己的模型与密钥，再用「应用到报告」启用。命令行可通过 `--provider`、`--model` 和 `--focus` 选择服务与调研问题；服务商所需环境变量可用上面的命令查看。命令行也会读取启动目录的本地 `.env`。

启用外部模型后，所选服务会收到导师姓名、机构、问题和调阅的书目摘要。网页 API key 默认仅用于当前配置，选择记住密钥时存入 macOS 钥匙串。请将书目、导入的网页、生成的报告和个人配置保存在本机。
