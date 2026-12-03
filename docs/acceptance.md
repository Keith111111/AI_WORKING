# 接手任务验收记录

日期：2026-12-03。范围仅为 AI_WORKING；所有测试正文和身份关系均为虚构数据。评估基线为 `42393ec`；本次实现随本文件与 CHANGELOG 一并提交，收发脚本 SHA256：`f0c9ff7c0509d247139f9e4168e31c7353fff198cf1fddf176e3cefed2f5e312`。

## 已通过：本地离线验收

环境：Linux x86_64，Python 3.10.12，SQLite 3.37.2。

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
```

结果：**34/34 通过**，10.771 秒；其中原有筛选测试 4 项、缺陷回归 3 项、CLI/通信边界集成 23 项、安装验收 4 项。

- 先补的 3 项回归在旧实现上均因目标断言失败；修复后通过。原有 4 项未删除，只把非 UUID 示例改为协议要求的 UUID。
- CLI 集成通过实际 Python 子进程与 gh 替身通信，状态使用实际 SQLite；包括 205 条评论分页、未确认重读、持久去重、冲突审阅、人工评论、旧游标迁移、严格批次确认和过期批次拒绝。
- 身份/权限测试包括数字 ID 冒用、未登记发件、无权 decision 的发件和收件、登记申请不激活、批准表改动后散列失效、公开库逐次声明与配置拒绝凭据字段。
- 发件测试包括同 ID 载荷绑定、正常重试、POST 接受但回执丢失、POST 未接受、显式人工恢复、双进程竞争只有一次 POST，以及双进程 ack 不回退。
- 安装只操作 TemporaryDirectory 中的显式 prefix/skill 目录；核实 CLI 与完整 Skill 可独立启动、重复安装、用户改动保护及符号链接拒绝。未写默认用户安装、配置、部署或业务目录。

GitHub Actions 只运行上述离线测试，配置了 Python 3.10/3.13；本记录的本地结果仅证明 3.10。远端 CI 状态以实际 Actions 回执为准，不预先记为通过。

## 部分通过：GitHub 真实往返

上一阶段已通过 GitHub 连接器发布并重新读取[问题](https://github.com/Keith111111/AI_WORKING/issues/2#issuecomment-7378323265)与[回答](https://github.com/Keith111111/AI_WORKING/issues/2#issuecomment-7378357060)，核对基线解析、目标筛选与引用关联。

这项证据使用同一账号且走连接器，不能代替当前版本的生产 CLI 或独立三方验收。

## 未完成：当前生产 CLI 的真实发件

已从官方 GitHub CLI Release 下载临时 gh 2.106.0，并按同一官方发布的 checksums 文件核对 SHA256；未修改系统或默认安装目录。`gh auth status --hostname github.com` 实测返回未登录。工具未读取凭据，也未冒用身份。

已实际启动真实链路脚本，gh 在认证预检返回 exit 4，未进入发件。因此，**当前版本 `agent_collab.py → gh → GitHub` 的真实发件尚未通过验收**。已提供显式启用的测试入口；在操作者自行登录后运行：

```bash
gh auth login --hostname github.com
python3 scripts/live_check.py --repo Keith111111/AI_WORKING --issue 2 --synthetic
```

该脚本只允许本仓库，使用临时配置、状态与同账号的两个虚构模块；会留下两条虚构评论，不改正式身份登记。检查：注册仍待批准、发件、同 ID 顺序重试无新增评论、定向收件、未确认重读、batch ack、不重复投递和关联回复。可通过 `--report-file NEW_PATH.json` 保存本地结果；不会自动上传报表或外部文件。替身 gh 不允许用于这项验收。

真实多页通信未运行；分页目前由 205 条离线记录覆盖。网络环境中的并发和限流结果不以替身数据冒充。

## 未运行：独立三方验收

仍按 [Issue #1](https://github.com/Keith111111/AI_WORKING/issues/1) 与 [pilot](pilot.md) 执行，需要三个独立登记身份、独立工作区和实际 Coding Agent。当前没有这些参与者，不能用同账号三种名字替代。

## 结论与边界

已确认范围内的工具实现、文档和离线验收完成。真实生产链和独立三方验收仍保留为未完成项；不能据此宣称整体验收通过。

工具只解决本地状态与消息协商，不保证跨电脑严格一次、公开消息保密、自动脱敏、远端指令安全执行或人类审批真实性。使用边界详见 [协议](protocol.md) 与 [使用说明](usage.md)。
