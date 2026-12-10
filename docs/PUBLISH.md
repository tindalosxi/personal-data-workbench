# 发布到 GitHub

本地仓库已经提交好（分支 `main`），只差一个远端。三条路，任选一条。

## 方式 A：给令牌，让脚本推（最快，不需要装 git）

1. 建空仓库：<https://github.com/new>（**不要**勾 README / .gitignore / LICENSE）
2. 建令牌：<https://github.com/settings/tokens/new?scopes=repo> → 勾 `repo` → 生成
3. 在本目录执行：

```powershell
$env:GH_TOKEN = "ghp_你的令牌"
python scripts/push_github.py 你的用户名/仓库名
```

脚本用纯 Python 的 dulwich 推送，令牌只在内存里拼 URL，不写进 `.git/config`。
推完 `origin` 会指向不带令牌的地址，以后可以直接 `git push`。

## 方式 B：装了 Git 之后手动推

```powershell
git init -b main          # 若还没有仓库
git add -A
git commit -m "chore: initial commit"
git remote add origin https://github.com/你的用户名/仓库名.git
git push -u origin main
```

## 方式 C：网页拖拽上传（没有 git、也不想用令牌）

1. 把 `dist/publish/` 里的内容当成一个文件夹
2. 在 GitHub 仓库页点 **Add file → Upload files**
3. 把文件夹里的**所有内容**拖进去（一次最多 100 个文件，超过分两批）
4. 提交信息写 `Initial commit`，点 **Commit changes**

> 注意：网页上传会丢可执行位和部分文件属性，本仓库没有可执行脚本依赖，影响不大。

## 推完之后

- 把 README 第一行的 CI 徽章补上（把 `OWNER/REPO` 换成真实地址）：
  ```markdown
  [![CI](https://github.com/OWNER/REPO/actions/workflows/ci.yml/badge.svg)](https://github.com/OWNER/REPO/actions/workflows/ci.yml)
  ```
- 打开 Actions 页面，第一次 CI 大约 1–2 分钟
- 想发 Release：`python desktop/package.py --dist --zip` 生成便携包，再拖到 Release 里

## 发之前的安全检查

```powershell
# 确认没有 key、没有本机路径
Select-String -Path (git ls-files) -Pattern "sk-[A-Za-z0-9]{16,}|D:[\\/]知识库"
```

仓库里不该出现：`data/`、`backups/`、`logs/`、`scratch/`、`desktop/runtime/`、`desktop/dist/`。
