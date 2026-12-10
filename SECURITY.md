# 安全说明

## 设计前提

这是一个**本机单用户**工具：

- Web 服务只监听 `127.0.0.1`，不对局域网或公网开放。
- 没有账号体系，也没有远程访问；谁能用这台电脑，谁就能用这个工具。
- 桌面版把 Electron 的 userData 放在 `data/agent/desktop-profile/`，与 DSH 隔离。

## 敏感数据在哪

| 文件 | 内容 | 是否进 git |
|---|---|---|
| `data/agent/config.json` | 模型接口地址、模型名、**API key** | 否（`.gitignore`） |
| `data/profile/secrets.md` | 你手动记录的口令/账号等 | 否 |
| `data/profile/me.md` | 姓名、单位、工号等个人信息 | 否 |
| `backups/*.zip` | 数据快照（不含 key，但含个人资料） | 否 |
| `data/agent/desktop-profile/` | 浏览器缓存、localStorage | 否 |

`/api/file` 接口对上述路径一律返回 403，并对路径做「必须位于项目目录内」的校验，防止目录穿越。

## 如果你要公开这个仓库

1. 确认 `.gitignore` 生效：`git ls-files | findstr /i "data\\ backups\\"` 应当没有输出。
2. 确认历史里没有 key：如果曾经提交过，用 `git filter-repo` 清理，**不要只删文件**。
3. key 泄露过的，去服务商后台吊销重建。
4. 公开前建议把 `data/` 换成一份脱敏的示例数据。

## 报告问题

本仓库是个人项目，没有正式的安全响应流程。发现漏洞请开 issue 标 `security`，或直接改代码提 PR。
