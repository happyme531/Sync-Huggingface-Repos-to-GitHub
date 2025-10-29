# Sync-Huggingface-Repos-to-GitHub / Hugging Face 仓库同步工具

English and Chinese documentation are provided side by side for easy sharing on GitHub.

项目提供中英双语说明，方便在 GitHub 上直接展示。

---

## Overview / 项目简介
- Mirrors Hugging Face repositories to GitHub with size/extension filters, auto README notice, and optional pushing.  
  将 Hugging Face 仓库同步到 GitHub，可按大小与后缀过滤文件，并自动插入同步声明与可选推送。
- Supports batch sync via configuration file and auto-creation of missing GitHub repos/branches.  
  支持通过配置文件批量同步，并可自动创建缺失的 GitHub 仓库或分支。
- Includes helper to crawl a Hugging Face user/org page and generate batch config.  
  附带脚本可从 Hugging Face 用户/组织主页抓取仓库并生成批量配置。

---

## Environment Requirements / 环境要求
- Python 3.9+ (recommend virtualenv) / Python 3.9 及以上（推荐虚拟环境）
- `pip install huggingface_hub` / 安装 `huggingface_hub`
- Network access to Hugging Face & GitHub / 可访问 Hugging Face 与 GitHub 的网络
- Git push access to target repos; GitHub auto-creation needs `GITHUB_TOKEN` with `repo` scope / 需具备推送权限；自动创建仓库需 `repo` 权限的 `GITHUB_TOKEN`
- Optional `HF_TOKEN` for private Hugging Face repos / 私有 Hugging Face 仓库需 `HF_TOKEN`

---

## Key Scripts / 核心脚本
- `sync_hf_to_github.py` – single or batch sync from Hugging Face to GitHub.  
  负责单仓库或批量同步。
- `generate_repos_file.py` – generate `repos.txt` from a Hugging Face owner page.  
  用于根据 Hugging Face 用户/组织主页生成批量配置文件。

---

## Usage: Single Repo / 单仓库同步
```bash
python sync_hf_to_github.py \
  --hf-repo-id username/model-name \
  --git-remote git@github.com:your-org/target-repo.git \
  --push \
  --github-token $GITHUB_TOKEN
```
- First run clones to `workspace/username__model-name`; target branch defaults to `main`.  
  首次运行会克隆到 `workspace/username__model-name`，默认同步 `main` 分支。
- Files larger than 10 MB or with `.onnx` extension are skipped (configurable).  
  默认跳过大于 10 MB 或 `.onnx` 后缀的文件，可自定义。
- README gets a bilingual notice linking back to Hugging Face.  
  README 会自动插入中英双语提示并链接回原仓库。
- `.gitattributes` LFS rules are removed before commit to avoid Git LFS uploads.  
  推送前会清理 `.gitattributes` 中的 LFS 规则，避免触发 Git LFS。

---

## Important Flags / 常用参数
- `--hf-repo-id` / Hugging Face repo id (`user/repo`)  
- `--git-remote` / 目标 GitHub 仓库地址（HTTPS 或 SSH）
- `--hf-repo-type` / 仓库类型：`model`、`dataset`、`space`
- `--revision` / Hugging Face 分支或版本，默认 `main`
- `--branch` / GitHub 目标分支，默认 `main`（不存在会自动创建）
- `--workdir` / 工作目录，默认 `workspace`
- `--max-bytes` / 最大文件体积，默认 10 MB
- `--skip-extensions` / 需忽略的后缀，默认 `.onnx`
- `--readme-filename` / 需更新的 README 名称，默认 `README.md`
- `--push` / 同步完成后执行 `git push`
- `--hf-token` / Hugging Face 访问 Token（可用环境变量）
- `--github-token` / GitHub Token，用于检测或创建远端仓库
- `--github-org` / 指定 GitHub 组织名，用于在组织下创建仓库
- `--github-private` / 创建仓库时设置为私有
- `--batch-file` / 批量同步配置文件（启用后可省略单仓库参数）

Auto creation triggers when: address points to `github.com`, a token is provided, and `--github-org` matches the remote owner if needed.  
满足：远程地址在 `github.com` 上、提供有效 Token、若为组织仓库则 `--github-org` 与远程一致时，将自动创建目标仓库。

---

## Batch Sync / 批量同步
Example `repos.txt`:
```
# hf_repo_id git_remote
userA/modelA https://github.com/orgA/modelA.git
userB/modelB,git@github.com:orgB/modelB.git
```

Command:
```bash
python sync_hf_to_github.py \
  --batch-file repos.txt \
  --push \
  --github-token $GITHUB_TOKEN
```

Notes / 注意事项：
- Lines support space or comma; `#` starts a comment.  
  每行可用空格或逗号分隔，`#` 开头为注释。
- Shared flags (e.g., `--max-bytes`, tokens) apply to all tasks.  
  共享参数会作用于所有同步任务。
- Failures are reported per repo; script exits non-zero if any task fails.  
  任一仓库同步失败会在列表中列出，最终返回非零状态码。

---

## Generate repos.txt / 一键生成批量配置
```bash
python generate_repos_file.py \
  --hf-owner my-user \
  --repo-types model,dataset \
  --github-template "https://github.com/my-org/{repo}.git" \
  --output repos.txt \
  --hf-token $HF_TOKEN
```

- `--repo-types` controls which repo categories to include (`model`, `dataset`, `space`).  
  指定需要收集的仓库类型，可多选。
- Template placeholders: `{repo_id}`, `{repo_owner}`, `{repo}`, `{owner}` (defaults to Hugging Face owner).  
  模板支持上述占位符，默认 `{owner}` 使用 Hugging Face 用户名，可通过 `--github-owner` 覆盖。
- Token optional but required for private repos.  
  访问私有仓库需传入 Token。
- Output is directly compatible with `--batch-file`.  
  输出可直接作为批量同步输入。

---

## Sync Workflow / 同步流程
1. Ensure local workspace exists; clone or init repository.  
   检查并克隆/初始化目标工作目录。
2. Wipe previous files except `.git`.  
   清空 `.git` 以外的文件和目录。
3. List Hugging Face files, filter by size/extension.  
   列出并过滤 Hugging Face 文件。
4. Download eligible files into workspace.  
   下载符合条件的文件到本地。
5. Insert bilingual README notice pointing to Hugging Face.  
   写入中英双语 README 提示指向原仓库。
6. Stage, commit, optionally push with timestamped message.  
   `git add`、提交并视情况执行 `git push`。

---

## FAQ / 常见问题
- Private Hugging Face repo? Provide `HF_TOKEN`.  
  私有仓库需设置 `HF_TOKEN`。
- Need larger files? Adjust `--max-bytes` or manage via Git LFS manually.  
  超过限制可调整 `--max-bytes` 或自行使用 Git LFS。
- Repo missing? Script auto-creates if token is provided; otherwise fails gracefully.  
  缺失仓库时在有 Token 的情况下自动创建。
- Batch run aborts mid-way? Check individual error messages; rerun will resume.  
  批量同步失败可查看具体错误，修复后重新执行。

---

## License / 许可
Choose a license before publishing on GitHub (MIT recommended).  
发布到 GitHub 前请补充合适的开源协议（建议 MIT）。

## 常见问题
- **如何处理私有仓库？** 设置环境变量 `HF_TOKEN`，或在命令中通过 `--hf-token` 指定。
- **遇到超大文件怎么办？** 调整 `--max-bytes` 或手动在 GitHub 侧使用 Git LFS。
- **脚本失败如何排查？** 查看命令行输出；脚本会将失败的 Git 或 API 命令以错误日志输出。

## 后续计划
- 增加多仓库批量同步能力
- 提供增量同步与删除同步策略
- 丰富错误重试与日志记录功能
