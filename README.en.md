# WenYanLu

[简体中文](README.md)

WenYanLu creates a standalone HTML research profile for a graduate advisor. Confirm the author's institution and identity, filter publications by year or topic, and open a collaborator to inspect shared papers and their sources. The interface and generated reports are in Chinese.

## Install and run

Use Python 3.10 or later. From the repository directory on macOS or Linux, run:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
wenyanlu-ui
```

On Windows, create the environment with `py -m venv .venv` and activate it with `.\.venv\Scripts\Activate.ps1` in PowerShell. Enter a school and author name in the local browser interface. Reports are saved under `outputs/界面报告/` in your working directory.

## Data and model access

Use OpenAlex for online lookup, or put your own bibliography JSON files in `bibliographies/` in the working directory. Supply your own OpenAlex credential through `OPENALEX_API_KEY` when needed. A confirmed Google Scholar profile or a locally saved profile page can provide a second source for coauthorship. DataCite thesis records can supply evidence for supervision.

Run `wenyanlu-report --bibliography PATH --output outputs/profile.html` to render a local bibliography offline. The Chinese README describes the input fields. For optional AI analysis, run `wenyanlu --list-providers` or configure a provider in the local interface. The selected service receives the research question and the bibliography excerpts used in its answer.
