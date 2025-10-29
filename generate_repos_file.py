#!/usr/bin/env python3
"""
Generate a repos.txt batch configuration from a Hugging Face user or organization page.

The script queries Hugging Face Hub for all repositories owned by the given user/org
and emits lines compatible with sync_hf_to_github.py batch mode:
    <hf_repo_id> <git_remote_url>
"""

from __future__ import annotations

import argparse
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Sequence, Set

from huggingface_hub import HfApi


VALID_REPO_TYPES = {"model", "dataset", "space"}
DEFAULT_REPO_TYPES = ("model",)


@dataclass(frozen=True)
class RepoRecord:
    repo_id: str
    repo_type: str


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="从 Hugging Face 主页批量生成 repos.txt 配置。",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--hf-owner", required=True, help="Hugging Face 用户或组织名称。")
    parser.add_argument(
        "--repo-types",
        default=",".join(DEFAULT_REPO_TYPES),
        help="需要收集的仓库类型，支持 model,dataset,space，用逗号分隔。",
    )
    parser.add_argument(
        "--github-template",
        default="https://github.com/{owner}/{repo}.git",
        help="GitHub 远端模板，支持占位符 {repo_id} {owner} {repo_owner} {repo}。",
    )
    parser.add_argument("--github-owner", default=None, help="覆盖模板中的 {owner} 值，默认等于 Hugging Face owner。")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("repos.txt"),
        help="输出文件路径。",
    )
    parser.add_argument(
        "--hf-token",
        default=os.getenv("HF_TOKEN"),
        help="可选 Hugging Face Token，用于访问私有仓库。",
    )
    return parser.parse_args(argv)


def collect_repo_ids(api: HfApi, owner: str, repo_types: Iterable[str], token: str | None) -> List[RepoRecord]:
    token_param = token if token else None
    repo_set: Set[str] = set()
    records: List[RepoRecord] = []
    for repo_type in repo_types:
        if repo_type == "model":
            iterator = api.list_models(author=owner, limit=None, full=False, token=token_param)
            attr = "modelId"
        elif repo_type == "dataset":
            iterator = api.list_datasets(author=owner, limit=None, full=False, token=token_param)
            attr = "id"
        elif repo_type == "space":
            iterator = api.list_spaces(author=owner, limit=None, token=token_param)
            attr = "id"
        else:
            continue
        for item in iterator:
            repo_id = getattr(item, attr)
            if repo_id in repo_set:
                continue
            repo_set.add(repo_id)
            records.append(RepoRecord(repo_id=repo_id, repo_type=repo_type))
    return records


def build_remote_url(template: str, repo_id: str, default_owner: str | None) -> str:
    if "/" in repo_id:
        repo_owner, repo_name = repo_id.split("/", 1)
    else:
        repo_owner, repo_name = "", repo_id
    owner = default_owner or repo_owner
    return template.format(repo_id=repo_id, owner=owner, repo_owner=repo_owner, repo=repo_name)


def write_output(records: List[RepoRecord], template: str, github_owner: str | None, output: Path) -> None:
    lines = []
    for record in sorted(records, key=lambda r: (r.repo_type, r.repo_id)):
        remote = build_remote_url(template, record.repo_id, github_owner)
        lines.append(f"{record.repo_id} {remote}")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def main(argv: Sequence[str]) -> int:
    args = parse_args(argv)
    repo_types = {item.strip() for item in args.repo_types.split(",") if item.strip()}
    unknown = repo_types - VALID_REPO_TYPES
    if unknown:
        raise SystemExit(f"不支持的 repo 类型: {', '.join(sorted(unknown))}")

    api = HfApi(token=args.hf_token)
    records = collect_repo_ids(api, args.hf_owner, repo_types or DEFAULT_REPO_TYPES, args.hf_token)
    if not records:
        print("未找到任何仓库，输出文件保持为空。")

    write_output(records, args.github_template, args.github_owner or args.hf_owner, args.output)
    print(f"已写入 {len(records)} 条记录到 {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(os.sys.argv[1:]))
