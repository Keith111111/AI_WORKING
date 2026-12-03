# AI_WORKING

跨开发者、跨仓库的 Coding Agent 协作试点（v0.1）。

## 安全边界
本仓库目前为公开仓库，仅允许虚构示例和通用工具。真实公司需求、接口、源码、日志、网络地址及凭据必须留在获公司授权的私有仓库。公开试点不得接入真实业务上下文。

## 使用方式
1. 每位开发者使用自己的 GitHub 身份，在本地安装并登录 GitHub CLI（gh auth login）。
2. 将 skills/agent-collab/SKILL.md 安装至各自 Coding Agent 的技能目录，或在项目 AGENTS.md 中引用。
3. 每个跨模块任务创建一个 Issue；任务编号就是通信线程。按 docs/protocol.md 发送结构化评论。
4. 开发前及关键节点读取对应 Issue 的新增消息；本地分析代码，仅同步必要且获授权的信息。
5. 正式接口契约使用版本化文件，Issue 记录协商与验收。重要变更由负责人确认。

## 当前边界
GitHub Issues 是持久化协作层，不会自动唤醒其他 Agent。首版采用主动拉取，不引入服务端、消息队列或模型 API。后续根据试点结果评估 Agent Mail / A2A。

## 文件
- docs/protocol.md：协作协议
- skills/agent-collab/SKILL.md：通用技能
- scripts/agent_collab.py：增量收件与受控发件
- docs/pilot.md：三方模拟验收
