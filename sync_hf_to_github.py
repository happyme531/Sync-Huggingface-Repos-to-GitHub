#!/usr/bin/env python3
"""
Utilities to synchronize a Hugging Face repository into a GitHub repository.

The script downloads files from Hugging Face while applying size and extension
filters, refreshes a local git checkout, injects a README notice, and prepares
the repository for pushing back to GitHub.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from huggingface_hub import HfApi, hf_hub_download
from huggingface_hub.hf_api import RepoFile


DEFAULT_MAX_BYTES = 10 * 1024 * 1024  # 10 MB
DEFAULT_SKIP_EXTENSIONS = {".onnx"}
README_NOTICE_TEMPLATE = """⚠️ Mirror notice / 镜像说明

This repository is a read-only mirror of the Hugging Face project `{repo_id}`.
Please download model weights, file updates, or raise pull requests directly at:
https://huggingface.co/{repo_id}

本仓库为 Hugging Face 项目 `{repo_id}` 的只读镜像。
如需下载模型权重、查看最新文件或提交 Pull Request，请访问：
https://huggingface.co/{repo_id}
"""


class SyncError(RuntimeError):
    """Raised when the sync process fails."""


@dataclass
class SyncConfig:
    hf_repo_id: str
    git_remote: str
    repo_type: str = "model"
    revision: str = "main"
    branch: str = "main"
    workdir: Path = Path("workspace")
    max_bytes: int = DEFAULT_MAX_BYTES
    skip_extensions: Set[str] = field(default_factory=lambda: set(DEFAULT_SKIP_EXTENSIONS))
    readme_filename: str = "README.md"
    push: bool = False
    hf_token: str | None = None
    github_token: str | None = None
    github_org: str | None = None
    github_private: bool = False

    @property
    def repo_dir(self) -> Path:
        safe_name = self.hf_repo_id.replace("/", "__")
        return self.workdir / safe_name


def parse_args(argv: Sequence[str]) -> SyncConfig:
    parser = argparse.ArgumentParser(
        description="Synchronize files from a Hugging Face repo to a GitHub repository.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--hf-repo-id", help="Source Hugging Face repo id, e.g. `username/model`.")
    parser.add_argument("--git-remote", help="Target GitHub git remote URL (https or ssh).")
    parser.add_argument("--hf-repo-type", default="model", choices=["model", "dataset", "space"])
    parser.add_argument("--revision", default="main", help="Revision on Hugging Face.")
    parser.add_argument("--branch", default="main", help="Target git branch to update.")
    parser.add_argument("--workdir", type=Path, default=Path("workspace"), help="Directory to store the git checkout.")
    parser.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES, help="Max file size copied from Hugging Face.")
    parser.add_argument(
        "--skip-extensions",
        default=",".join(sorted(DEFAULT_SKIP_EXTENSIONS)),
        help="Comma separated list of file extensions to skip (case-insensitive).",
    )
    parser.add_argument("--readme-filename", default="README.md", help="README name to create/update.")
    parser.add_argument("--push", action="store_true", help="Push updates to the remote after syncing.")
    parser.add_argument(
        "--hf-token",
        default=os.getenv("HF_TOKEN"),
        help="Hugging Face token with read access. Defaults to $HF_TOKEN if set.",
    )
    parser.add_argument(
        "--github-token",
        default=os.getenv("GITHUB_TOKEN"),
        help="GitHub token with repo scope,用于在目标仓库不存在时自动创建，默认读取环境变量 GITHUB_TOKEN。",
    )
    parser.add_argument(
        "--github-org",
        default=None,
        help="若要在某个组织下创建仓库，指定组织名称；默认在当前 token 对应的用户空间创建。",
    )
    parser.add_argument(
        "--github-private",
        action="store_true",
        help="创建 GitHub 仓库时设置为 private，默认公开。",
    )
    parser.add_argument(
        "--batch-file",
        type=Path,
        help="批量同步配置文件，每行 `hf_repo_id,git_remote` 或用空格分隔。",
    )

    args = parser.parse_args(argv)

    skip_exts = {
        ext.strip().lower() if ext.strip().startswith(".") else f".{ext.strip().lower()}"
        for ext in args.skip_extensions.split(",")
        if ext.strip()
    }

    workdir = args.workdir.expanduser().resolve()

    if args.batch_file:
        args.batch_file = args.batch_file.expanduser().resolve()

    config = SyncConfig(
        hf_repo_id=args.hf_repo_id,
        git_remote=args.git_remote,
        repo_type=args.hf_repo_type,
        revision=args.revision,
        branch=args.branch,
        workdir=workdir,
        max_bytes=args.max_bytes,
        skip_extensions=skip_exts or set(DEFAULT_SKIP_EXTENSIONS),
        readme_filename=args.readme_filename,
        push=args.push,
        hf_token=args.hf_token,
        github_token=args.github_token,
        github_org=args.github_org,
        github_private=args.github_private,
    )
    setattr(config, "batch_file", args.batch_file)
    return config


def list_files(api: HfApi, config: SyncConfig) -> List[RepoFile]:
    tree = api.list_repo_tree(
        repo_id=config.hf_repo_id,
        repo_type=config.repo_type,
        revision=config.revision,
        recursive=True,
    )
    files: List[RepoFile] = []
    for item in tree:
        if not isinstance(item, RepoFile):
            continue
        ext = Path(item.path).suffix.lower()
        if ext in config.skip_extensions:
            continue
        if item.size is not None and item.size > config.max_bytes:
            continue
        files.append(item)
    return files


def download_file(repo_id: str, file_path: str, config: SyncConfig) -> Path:
    # huggingface_hub stores downloads in a cache; copy into the repo after download.
    cached_file = hf_hub_download(
        repo_id=repo_id,
        filename=file_path,
        repo_type=config.repo_type,
        revision=config.revision,
        token=config.hf_token,
    )
    return Path(cached_file)


def copy_files_into_repo(files: Iterable[RepoFile], config: SyncConfig) -> None:
    repo_dir = config.repo_dir
    for repo_file in files:
        cached_path = download_file(config.hf_repo_id, repo_file.path, config)
        target_path = repo_dir / repo_file.path
        target_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(cached_path, target_path)


def sanitize_gitattributes(config: SyncConfig) -> None:
    path = config.repo_dir / ".gitattributes"
    if not path.exists():
        return
    lines = path.read_text(encoding="utf-8").splitlines()
    filtered = [line for line in lines if "filter=lfs" not in line]
    if not filtered:
        path.unlink()
        return
    filtered_text = "\n".join(filtered).strip()
    if filtered_text:
        path.write_text(f"{filtered_text}\n", encoding="utf-8")
    else:
        path.unlink()


def clean_repo_workspace(repo_dir: Path) -> None:
    for entry in repo_dir.iterdir():
        if entry.name == ".git":
            continue
        if entry.is_dir():
            shutil.rmtree(entry)
        else:
            entry.unlink()


def ensure_git_checkout(config: SyncConfig) -> None:
    repo_dir = config.repo_dir
    repo_dir.parent.mkdir(parents=True, exist_ok=True)
    if not repo_dir.exists():
        ensure_remote_repo_exists(config)
        branch_exists = remote_branch_exists(config.git_remote, config.branch, repo_dir.parent)
        if branch_exists:
            clone_cmd = ["git", "clone", "--branch", config.branch, "--single-branch", config.git_remote, str(repo_dir)]
        else:
            clone_cmd = ["git", "clone", "--single-branch", config.git_remote, str(repo_dir)]
        run_cmd(clone_cmd, cwd=repo_dir.parent)
        if not branch_exists:
            run_cmd(["git", "checkout", "-B", config.branch], cwd=repo_dir)
    elif not (repo_dir / ".git").exists():
        raise SyncError(f"{repo_dir} exists but is not a git repository.")
    else:
        run_cmd(["git", "fetch", "origin"], cwd=repo_dir)
        remote_has_branch = remote_branch_exists(config.git_remote, config.branch, repo_dir)
        if remote_has_branch and remote_tracking_branch_exists(repo_dir, config.branch):
            run_cmd(["git", "checkout", config.branch], cwd=repo_dir)
            try:
                run_cmd(["git", "reset", "--hard", f"origin/{config.branch}"], cwd=repo_dir)
            except SyncError:
                run_cmd(["git", "checkout", "-B", config.branch], cwd=repo_dir)
        else:
            run_cmd(["git", "checkout", "-B", config.branch], cwd=repo_dir)


def ensure_remote_repo_exists(config: SyncConfig) -> None:
    parsed = parse_github_remote(config.git_remote)
    if parsed is None:
        # 非 GitHub 地址直接跳过创建逻辑
        return
    owner, repo = parsed
    if github_repo_exists(owner, repo, config.github_token):
        return
    if config.github_token is None:
        raise SyncError(
            f"GitHub 仓库 {owner}/{repo} 不存在，且未提供 --github-token 或环境变量 GITHUB_TOKEN，无法自动创建。"
        )
    create_github_repo(owner, repo, config)


def parse_github_remote(remote: str) -> Optional[Tuple[str, str]]:
    if remote.startswith("git@"):
        # e.g. git@github.com:owner/repo.git
        try:
            host_path = remote.split(":", 1)[1]
        except IndexError:
            return None
        if not remote.startswith("git@github.com"):
            return None
    else:
        # https://github.com/owner/repo.git
        parsed = urllib.parse.urlparse(remote)
        if parsed.netloc != "github.com":
            return None
        host_path = parsed.path.lstrip("/")
    if host_path.endswith(".git"):
        host_path = host_path[:-4]
    parts = host_path.split("/")
    if len(parts) != 2:
        return None
    owner, repo = parts
    return owner, repo


def github_repo_exists(owner: str, repo: str, token: Optional[str]) -> bool:
    url = f"https://api.github.com/repos/{owner}/{repo}"
    try:
        response = github_api_request("GET", url, token)
        return response["status"] == 200
    except SyncError:
        return False


def create_github_repo(owner: str, repo: str, config: SyncConfig) -> None:
    payload: Dict[str, object] = {"name": repo, "private": config.github_private}
    if config.github_org:
        if owner != config.github_org:
            raise SyncError(
                f"GitHub 远程仓库指向 {owner}/{repo}，但 --github-org 指定为 {config.github_org}，请确保一致。"
            )
        url = f"https://api.github.com/orgs/{config.github_org}/repos"
    else:
        url = "https://api.github.com/user/repos"
    response = github_api_request("POST", url, config.github_token, payload)
    status = response["status"]
    if status not in (200, 201):
        raise SyncError(f"创建 GitHub 仓库失败，状态码 {status}：{response['body']}")


def github_api_request(
    method: str, url: str, token: Optional[str], payload: Optional[Dict[str, object]] = None
) -> Dict[str, object]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "hf-sync-script",
    }
    data = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request) as resp:
            body = resp.read().decode("utf-8")
            return {"status": resp.getcode(), "body": body}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8")
        if exc.code == 404:
            return {"status": 404, "body": body}
        raise SyncError(f"GitHub API 请求失败：{exc.code} - {body}") from exc


def remote_branch_exists(remote: str, branch: str, cwd: Path) -> bool:
    if not branch:
        return False
    try:
        output = run_cmd(["git", "ls-remote", "--heads", remote, branch], cwd=cwd, capture_output=True)
    except SyncError:
        return False
    return bool(output.strip())


def remote_tracking_branch_exists(cwd: Path, branch: str) -> bool:
    try:
        run_cmd(["git", "rev-parse", "--verify", f"origin/{branch}"], cwd=cwd, capture_output=True)
    except SyncError:
        return False
    return True



def load_batch_tasks(config: SyncConfig) -> List[Tuple[str, str]]:
    batch_path: Optional[Path] = getattr(config, "batch_file", None)
    if not batch_path:
        return []
    if not batch_path.exists():
        raise SyncError(f"批量配置文件 {batch_path} 不存在")
    tasks: List[Tuple[str, str]] = []
    for idx, raw_line in enumerate(batch_path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [part.strip() for part in line.replace(",", " ").split()]
        if len(parts) < 2:
            raise SyncError(
                f"批量配置文件 {batch_path} 第 {idx} 行格式不正确，应至少包含 Hugging Face 仓库和 Git 远程地址：{raw_line}"
            )
        hf_repo_id, git_remote = parts[0], parts[1]
        tasks.append((hf_repo_id, git_remote))
    if not tasks:
        raise SyncError(f"批量配置文件 {batch_path} 中未找到有效任务")
    return tasks


def replace_config(config: SyncConfig, **updates: object) -> SyncConfig:
    allowed_updates = {k: v for k, v in updates.items() if hasattr(config, k)}
    new_config = replace(config, **allowed_updates)
    setattr(new_config, "batch_file", getattr(config, "batch_file", None))
    return new_config


def update_readme(config: SyncConfig) -> None:
    repo_dir = config.repo_dir
    readme_path = repo_dir / config.readme_filename
    notice = README_NOTICE_TEMPLATE.format(repo_id=config.hf_repo_id)
    if readme_path.exists():
        content = readme_path.read_text(encoding="utf-8")
        if notice in content:
            return
        new_content = f"{notice}\n\n{content}"
    else:
        new_content = f"{notice}\n"
    readme_path.write_text(new_content, encoding="utf-8")


def stage_commit_push(config: SyncConfig) -> None:
    repo_dir = config.repo_dir
    run_cmd(["git", "add", "--all"], cwd=repo_dir)
    status = run_cmd(["git", "status", "--porcelain"], cwd=repo_dir, capture_output=True)
    if not status.strip():
        return
    timestamp = _dt.datetime.utcnow().strftime("%Y-%m-%d %H:%M:%SZ")
    message = f"Sync from Hugging Face {config.hf_repo_id} ({timestamp})"
    run_cmd(["git", "commit", "-m", message], cwd=repo_dir)
    if config.push:
        run_cmd(["git", "push", "origin", config.branch], cwd=repo_dir)


def run_cmd(cmd: Sequence[str], cwd: Path, capture_output: bool = False) -> str:
    try:
        completed = subprocess.run(
            cmd,
            cwd=str(cwd),
            check=True,
            stdout=subprocess.PIPE if capture_output else None,
            stderr=subprocess.STDOUT if capture_output else None,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        output = exc.stdout if capture_output else ""
        raise SyncError(f"Command {' '.join(cmd)} failed with code {exc.returncode}\n{output}") from exc
    return completed.stdout if capture_output and completed.stdout is not None else ""


def main(argv: Sequence[str]) -> int:
    config = parse_args(argv)
    if config.batch_file is None and (not config.hf_repo_id or not config.git_remote):
        raise SystemExit("必须指定 --hf-repo-id 与 --git-remote，或者通过 --batch-file 提供批量配置。")

    api = HfApi(token=config.hf_token)

    tasks = load_batch_tasks(config)
    if not tasks:
        tasks = [(config.hf_repo_id, config.git_remote)]

    overall_errors: List[str] = []
    for idx, (hf_repo_id, git_remote) in enumerate(tasks, start=1):
        print(f"[{idx}/{len(tasks)}] Syncing {hf_repo_id} -> {git_remote}")
        task_config = replace_config(config, hf_repo_id=hf_repo_id, git_remote=git_remote)
        try:
            ensure_git_checkout(task_config)
            clean_repo_workspace(task_config.repo_dir)

            repo_files = list_files(api, task_config)
            copy_files_into_repo(repo_files, task_config)
            sanitize_gitattributes(task_config)
            update_readme(task_config)

            stage_commit_push(task_config)
            print(f"Synced {len(repo_files)} files into {task_config.repo_dir}")
        except SyncError as err:
            error_msg = f"{hf_repo_id} -> {git_remote}: {err}"
            print(f"[sync error] {error_msg}", file=sys.stderr)
            overall_errors.append(error_msg)

    if overall_errors:
        print("Some tasks failed:", file=sys.stderr)
        for msg in overall_errors:
            print(f" - {msg}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except SyncError as err:
        print(f"[sync error] {err}", file=sys.stderr)
        raise SystemExit(1)
