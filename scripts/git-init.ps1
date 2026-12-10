# 一键把项目变成 git 仓库（本机没装 Git 时先装 Git for Windows）
#
# 用法（在项目根目录）：
#     powershell -ExecutionPolicy Bypass -File scripts\git-init.ps1
#     powershell -ExecutionPolicy Bypass -File scripts\git-init.ps1 -Remote https://github.com/you/repo.git
#
# 做的事：检查 git → init → 设置本地 user → add → 首次 commit → 打印远程推送命令

param(
    [string]$Remote = "",
    [string]$Branch = "main"
)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

$git = Get-Command git -ErrorAction SilentlyContinue
if (-not $git) {
    Write-Host "没找到 git。先装 Git for Windows：https://git-scm.com/download/win" -ForegroundColor Yellow
    Write-Host "装完重开一个终端，再跑本脚本。" -ForegroundColor Yellow
    exit 1
}

if (Test-Path .git) {
    Write-Host "已经是 git 仓库，跳过 init。"
} else {
    git init -b $Branch | Out-Null
    Write-Host "已初始化仓库（分支 $Branch）"
}

if (-not (git config user.name)) { git config user.name "doc-factory" }
if (-not (git config user.email)) { git config user.email "doc-factory@local" }

# 提交前自检：确保敏感文件没被跟踪
git add -A
$bad = git ls-files | Select-String -Pattern '^(data/|backups/|logs/|desktop/runtime/|desktop/dist/|\.env)' 
if ($bad) {
    Write-Host "发现本该忽略的文件，先修正 .gitignore：" -ForegroundColor Red
    $bad | ForEach-Object { Write-Host "  $_" }
    exit 1
}

$count = (git diff --cached --name-only | Measure-Object).Count
if ($count -eq 0) {
    Write-Host "没有需要提交的改动。"
} else {
    git commit -m "chore: initial import of personal data hub / document factory" | Out-Null
    Write-Host "已提交 $count 个文件。"
}

if ($Remote) {
    if (-not (git remote)) { git remote add origin $Remote }
    Write-Host ""
    Write-Host "下一步："
    Write-Host "  git push -u origin $Branch"
} else {
    Write-Host ""
    Write-Host "下一步（在 GitHub 建空仓库后）："
    Write-Host "  git remote add origin <你的仓库地址>"
    Write-Host "  git push -u origin $Branch"
}
