# Third-party notices

Pyrite's own code is under the [MIT License](LICENSE). It bundles two things made by others, the state outlines and the job counts below, and no third-party code or fonts: the dashboard's HTML, CSS and JavaScript are its own, and the core runs on the Python standard library.

`tools/assay` and `tools/drillcore` are copies of packages kept in [Drillcore](https://github.com/3DTHNeal/drillcore). They aren't third-party: Drillcore has the same author and the same MIT License, and they use the standard library only.

## Shipped with Pyrite

`tools/pyrite/static/us-states.json`, the outlines the map on Prospects is drawn on, is the U.S. Census Bureau's cartographic boundary files of 2017, which are in the public domain, as redistributed by [us-atlas](https://github.com/topojson/us-atlas) 3.0.1 and trimmed by `art/map/build.py`. us-atlas is under the ISC License:

> Copyright 2013-2019 Michael Bostock
>
> Permission to use, copy, modify, and/or distribute this software for any purpose with or without fee is hereby granted, provided that the above copyright notice and this permission notice appear in all copies.
>
> THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.

The files in `tools/pyrite/static/jobs/`, the country stretched by where the jobs are, are made by `art/map/stretch.py` from the U.S. Census Bureau's County Business Patterns, cartographic boundary files and metropolitan area list, all of 2023 and all in the public domain. They come from the Bureau itself, and nothing of anyone else's is in them.

The software below is installed or run separately, under its own license. It's listed here so you know what you're agreeing to when you install it.

## Python packages you install

| Package | Used for | License |
|---|---|---|
| [python-docx](https://github.com/python-openxml/python-docx) | Building `.docx` resumes and letters (`tools/requirements.txt`) | MIT |
| [Playwright for Python](https://github.com/microsoft/playwright-python) | Experimental Workday autofill (`tools/requirements-autofill.txt`) | Apache License 2.0 |

`python -m playwright install chromium` downloads a Chromium build. Chromium and the components it includes have their own licenses, which come with the download.

## Programs Pyrite runs, if you have them

| Program | Used for | Terms |
|---|---|---|
| [Claude Code](https://claude.com/claude-code) | Triage, drafting, refreshes, interview prep and the Gmail connector | Anthropic's terms for your account |
| [LibreOffice](https://www.libreoffice.org/) | Converting `.docx` to `.pdf` | Mozilla Public License 2.0 |
| Microsoft Word | Converting `.docx` to `.pdf`, instead of LibreOffice | Microsoft's license for your copy |
| [poppler](https://poppler.freedesktop.org/) `pdftotext` or [pypdf](https://github.com/py-pdf/pypdf) | Reading PDFs in `tools/check_public.py` | GPL 2.0 or later (poppler), BSD 3-Clause (pypdf) |

## Used only in CI

| Tool | Used for | License |
|---|---|---|
| [gitleaks](https://github.com/gitleaks/gitleaks) | Scanning for credentials | MIT |
| [gitleaks-action](https://github.com/gitleaks/gitleaks-action) | Running gitleaks in GitHub Actions | Its own license: free on a personal account, while a repository owned by an organization needs a license key |

## Outside sources in the documentation

[docs/resume-playbook.md](docs/resume-playbook.md) summarizes and cites published research, vendor guides and documentation, with a link to each. Those works belong to their authors. The playbook paraphrases them and doesn't reproduce them.
