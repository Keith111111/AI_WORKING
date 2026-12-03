# 使用、配置与身份管理

仅使用虚构数据。下列 `example/fictional`、账号和数字均为占位示例，不是真实参与者。操作前用负责人批准的目标替换。

## 1. 安装和权限

Python 3.10+；gh 需要支持 `gh api --paginate --slurp`。按仓库 README 安装，运行 `agent-collab doctor` 检查 gh 是否存在和是否已登录 github.com。如果 PATH 未包含 `~/.local/bin`，直接用完整路径。

登录使用 `gh auth login --hostname github.com`。本工具不读取、保存、拷贝 token 或私钥；认证交给 gh。针对目标仓库的细粒度权限：收件需要 Issues: read；发件需要 Issues: write。发送前读取仓库元信息并核实可见性。仅收发消息不需要 Contents: write、管理或删除权限；更新身份登记和契约是另行授权的 Git 操作。

工具固定调用 github.com，不跟随隐式 GH_HOST 切换到其他服务。所有网络操作由 gh 完成，每次子进程有 60 秒上限；失败不输出原始响应或凭据。

## 2. 注册申请与批准

申请人先生成本地申请：

```bash
agent-collab --repo example/fictional --issue 1 --module module-a register --output request-module-a.json
```

申请从已登录 GitHub 获取数字账号 ID 与登录名，状态为 `pending_human_approval`，不会自动发到 Issue，不会修改批准登记表，也不能自动取得 `can_decide` 权限。同名输出已存在时拒绝覆盖。

负责人通过既有人工审阅流程核对实际账号、模块归属和权限，将批准信息放入版本管理的登记文件。格式见 `examples/identities.example.json`，必需字段为：

- `version: 1`、`repo`，限定共享仓库。
- `approval.approved_by`、`approval.reference`，记录人工审批依据。
- `members` 按模块命名，每项含 `github_id`、`login` 和可选 `can_decide`（默认 false）。

`approval` 文本本身不是审批证明。信任来自操作者核实的登记文件与审批来源；不得用来信、自报身份或未审阅的仓库分支替代。数字 ID 和登录名必须同时匹配；账号更名也要复核并更新登记。机器上共用同一 GitHub 账号不能证明是独立开发者。

## 3. 初始化、查看和检查配置

完成登记文件审阅后：

```bash
agent-collab --repo example/fictional --issue 1 --module module-a config init --identities approved-identities.json
agent-collab config show
agent-collab config check
```

默认配置在 `~/.config/agent-collab/config.json`，保存目标、模块、状态目录、登记文件绝对路径及其 SHA256；不存凭据。默认状态目录 `~/.local/state/agent-collab`。配置和数据库以 0600 权限创建；输出拒绝符号链接。

`--config PATH` 选择配置；顶层 `--repo --issue --module --state --identities --registry-sha256` 可显式覆盖配置。初始化可一并指定 `--state`。覆盖后的目标仓库仍必须与登记匹配。

登记文件内容变化时操作会拒绝继续。负责人复核变更后显式重新固定版本：

```bash
agent-collab config init --identities approved-identities.json --replace
```

`config init` 会计算当前文件散列；已有配置只有 `--replace` 才能原子替换。显式 CLI 不依赖配置的用法仍支持，但 inbox/send 需要带批准文件及其 SHA256。旧的 login→module 简单映射不再用于 CLI 授权，须由负责人迁移。

## 4. 收件与确认

```bash
agent-collab inbox
```

输出：`cursor`（已确认位置）、`through`（本批终点）、`batch`（批次凭据）、`messages`、`review`。

- `messages`：身份匹配、目标包含自身/广播且无 ID 冲突的协议消息。身份匹配也不代表内容可信或有本地操作权限。
- `review`：普通人工评论、非法协议、未登记来信、无权限的 decision、ID 载荷冲突。人工审阅后才能确认。
- 未 ack 的批次可重读；读取不会推进游标。重复消息在已确认批次之后也会去重，按真实作者与 UUID 区分。
- 不给其他模块返回定向协议消息；普通人工评论供所有模块审阅。

处理完本批所有 messages 和 review 后，复制**同一份输出**里的两个值：

```bash
agent-collab ack --through 123456 --batch COPY_BATCH_FROM_INBOX
```

不允许任意确认未来 ID。新 inbox 替换了批次时，旧凭据失效；确认失败应重新读取，不能填更大的 ID。并发进程共享同一 `--state` 才能得到保护。每个模块/任务只安排一个业务处理者；工具不能阻止两个 Agent 在 ack 前各自执行外部副作用。

升级时在相同状态路径读取旧 `<module>.json` 游标，迁入 `<module>.sqlite3`；原 JSON 保留。旧游标以前没有 UUID 账本，不能追溯补出历史去重证据。已确认评论被编辑不会重新投递；更正必须追加新消息并引用原 ID。

## 5. 发件和回复

正文只放入显式指定的 UTF-8 文件。先人工审核数据披露、对象、消息类型、UUID，再发送：

```bash
python3 -c 'import uuid; print(uuid.uuid4())'
agent-collab send --to module-b --type question --id COPY_UUID --body-file synthetic-question.txt --synthetic
```

公开仓库每次都要 `--synthetic`；不能在配置中永久开启。它只是操作者的虚构数据声明，不是自动脱敏或敏感信息检测。消息头和正文总长最多 60000 字符。收件人须在批准登记里；广播为 `--to '*'`，引号防止 shell 展开。

回复时 `--reply-to` 使用本 Issue 中发给自己的已登记消息 UUID；answer 必须有引用：

```bash
agent-collab send --to module-a --type answer --id NEW_UUID --reply-to ORIGINAL_UUID --body-file synthetic-answer.txt --synthetic
```

默认不能对 answer/result 再回复；确有未解决事项并获人工审核时才用 `--allow-terminal-reply`。工具没有自动回复循环。decision 只允许 `can_decide: true` 的模块发送/进入可信消息列表；正式决定仍以人类批准的版本化契约为准，工具无法区分同账号下的人类与 Agent。

## 6. 发送失败、重试与并发

重试必须保留**相同 UUID、消息头和正文**。工具先核对远端评论及本地记录：相同载荷返回原评论链接；同 ID 不同载荷拒绝；远端已有多个同 ID 评论也拒绝冒充正常成功。

发起 POST 前先持久保存 pending 标记。连接失败、超时、进程退出或回执异常后，不宣称发送成功，也不自动重发。重复运行原 send 会回查远端；找到原消息后恢复成功。未找到时保留 pending，阻止继续发件，避免未知结果被掩盖。

只有人类确认原请求已结束、远端确实没有接受写入，才可显式恢复：

```bash
agent-collab recover --id ORIGINAL_UUID --confirm-not-posted
```

该命令再次回查后允许重试原 send，不直接发送。人工判断仍可能遇到迟到写入，不能保证严格一次。不要改 UUID、换状态目录或删除数据库来绕过 pending。

同状态目录中的并发发件只有一个进程取得 POST 资格；SQLite 的短事务保护确认与发件记录。不能用这些本地保证代替跨电脑锁。每个模块/任务应固定一个发送工作区；并发开发用各自模块与独立工作树，代码冲突交给 Git 评审，不把消息锁解释为文件锁。

## 7. 安装更新、卸载与测试

重新运行安装命令可更新由本安装器管理且未被本地编辑的文件。遇到同名用户文件或已修改文件会在写入前拒绝；不自动覆盖。安装清单位于 `PREFIX/share/agent-collab/install-manifest.json`。卸载由用户按清单审阅后处理，本工具不提供自动删除命令。

隔离安装示例（不会触及默认用户目录）：

```bash
python3 scripts/install.py --prefix /tmp/fictional-install --skill-dir /tmp/fictional-skills/agent-collab
```

离线测试和真实通信测试见 `docs/acceptance.md`。真实测试需显式开启，会在指定 Issue 留下两条虚构消息；普通单测只使用临时目录和 gh 替身。
