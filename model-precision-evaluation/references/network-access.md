# Network Access Guide

Jump to the section you need.

Re-probe the exact URL before use. Use mirrors mainly for package access.

## 1. Network Probe URLs

Probe these URLs in priority order. Stop at the first success. If any one URL is reachable, treat the network as usable.

| Priority | Target | URL | Why probe it |
|---|---|---|---|
| 1 | Aliyun PyPI | `https://mirrors.aliyun.com/pypi/simple/pip/` | Checks Aliyun PyPI access. |
| 2 | Huawei Cloud PyPI | `https://repo.huaweicloud.com/repository/pypi/simple/pip/` | Checks Huawei Cloud PyPI access. |
| 3 | ModelScope datasets | `https://www.modelscope.cn/datasets` | Checks dataset-portal access. |
| 4 | GitHub repo page | `https://github.com/open-compass/opencompass` | Checks direct GitHub access. |

If all probe URLs fail, return to Step 0 in `SKILL.md` and follow its required wait handling. Do not treat partial probe failure or single-site failure as proof that the full network check has failed.

## 2. Python Package Source Priority

When a Python package must be installed with `pip`, prefer a domestic mirror and try the package sources below in order.

| Priority | Source | Base URL | Suggested probe |
|---|---|---|---|
| 1 | Aliyun PyPI | `https://mirrors.aliyun.com/pypi/simple` | `https://mirrors.aliyun.com/pypi/simple/pip/` |
| 2 | Huawei Cloud PyPI | `https://repo.huaweicloud.com/repository/pypi/simple` | `https://repo.huaweicloud.com/repository/pypi/simple/pip/` |
| 3 | Tsinghua PyPI | `https://pypi.tuna.tsinghua.edu.cn/simple` | `https://pypi.tuna.tsinghua.edu.cn/simple/pip/` |

Usage rules:

- When using `pip`, try these mirrors in order instead of defaulting to the global upstream index.
- Probe the exact package index page, not just the mirror homepage.
- If the required version is missing, move to the next mirror immediately.
