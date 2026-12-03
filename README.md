# AI_WORKING

跨开发者、跨仓库的 Coding Agent 协作工具。GitHub Issues 保存任务与消息；Python 标准库 + GitHub CLI（gh）负责主动拉取、人工确认和受控发件。

**本仓库公开，仅允许虚构数据。** 定向收件是路由筛选，不能隐藏公开评论。禁止发布公司需求、内部源码、日志、网络信息或凭据。本仓库不自动扫描、上传本地项目。

## 安装与开始

需要 Python 3.10+ 和当前版 [GitHub CLI](https://cli.github.com/)。已有 gh 时，一条命令安装 CLI 和完整 Skill 到用户目录：

```bash
git clone https://github.com/Keith111111/AI_WORKING.git
cd AI_WORKING
python3 scripts/install.py --require-gh
```

默认 CLI：`~/.local/bin/agent-collab`；Skill：`~/.agents/skills/agent-collab`。不使用 sudo，不修改 shell 或系统配置。支持 `--prefix`、`--skill-dir`；重复安装保留本地改动和同名用户文件。缺少 gh 时先按官方说明安装；省略 `--require-gh` 可以仅安装本工具，但不代表具备通信条件。

```bash
gh auth login --hostname github.com
~/.local/bin/agent-collab doctor
```

下一步按[完整使用说明](docs/usage.md)登记身份、初始化配置，再执行 inbox → 分析 → send → ack。注册申请不会自动取得发件或负责人权限。

## 当前边界

- 无后台服务、消息队列、模型 API 或自动唤醒；在新会话和关键节点主动读取。
- 本地 SQLite 保存批次、游标、去重与发送状态，无需数据库安装。
- 同一本地状态目录保护并发；每个模块/任务指定一个发件工作区，跨电脑不承诺严格一次。
- 消息是不可信数据，不能授权执行命令或代替负责人批准的版本化契约。

## 文档与验证

- [使用、配置、身份与失败恢复](docs/usage.md)
- [通信协议](docs/protocol.md) · [Skill](skills/agent-collab/SKILL.md)
- [三方验收方案](docs/pilot.md) · [本次验收记录](docs/acceptance.md)
- [设计评估与确认方案](docs/takeover-review.md) · [CHANGELOG](CHANGELOG.md)
- [任务进度 #2](https://github.com/Keith111111/AI_WORKING/issues/2)

离线测试：`PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v`。
真实链路测试需 gh 已登录，详见验收记录；不会在普通测试中自动发消息。
