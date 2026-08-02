# AI 虚拟队伍

该目录为四队 CTFBox 训练场增加三支 LLM 对手。它通过 OpenAI-compatible Chat Completions API 获取每轮计划，然后只在各自的 Incus VM 内执行计划。

## 队伍角色

- Team 2：偏进攻，保住 SLA 后优先维护可重复利用的 Exploit；
- Team 3：均衡，在审计、修补、攻击和维护之间切换；
- Team 4：偏防守，先加固和分析日志，再进行低风险反击。

配置位于 `config.json`。默认每队每 Tick 最多调用一次模型，每场最多 120 次，每次最多执行 6 个动作，命令超时 60 秒。赛前防守时间由 CTFBox 的 Grace Period 提供；正式开赛后模型和确定性攻击器均可攻击。

## 双层对手驱动

AI 队伍由两层组成：

1. `baseline_exploits.py` 根据公开 Flag ID，对仓库自带的三个漏洞路径执行确定性攻击并使用该 AI 队自己的 Token 提交 Flag；
2. LLM Runner 继续审计己方源码、修补服务、分析结果和开发其他攻击策略。

基线攻击覆盖：

- `PCSS`：数据库目录相对路径读取；
- `Pwnzer0tt1Shop-Article`：伪造本地代理来源后购买文章；
- `Pwnzer0tt1Shop-User`：登录接口未校验密码。

这保证未修补的真人队伍会收到真实攻击并产生失分，同时保留模型的动态行为。若真人修复对应漏洞，基线 Exploit 应失败；模型仍可尝试寻找替代路径。

## 安全边界

- Team 2、3、4 的命令分别只在 `vm2`、`vm3`、`vm4` 内执行；
- 防守阶段拒绝跨队通信；攻击阶段只允许实验网 `10.60.1.1`～`10.60.4.1`；
- 拒绝外部 URL/IP、`nsenter`、宿主 Docker Socket、挂载、内核模块、特权容器等高风险片段；
- 队伍 Token 仅由 Runner 从 CTFBox `config.json` 读取并用于提交 Flag，不发送给模型；
- Provider Key 只从进程环境读取，不写入命令行、Prompt、状态或日志；
- Gameserver 不可用或轮次小于 0 时，Runner 等待且不调用模型。
- 确定性 Exploit 只接收公开 Flag ID，不接收队伍 Token；Runner 在提取后单独完成提交。

这些是纵深防御，不是不可绕过的强沙箱。模型生成的是 VM 内任意 Shell 命令，应当只在可丢弃、无重要数据、限制出站流量的训练环境运行。

## Provider 配置

```bash
sudo install -d -m 0700 /etc/ctfbox-ai-bots
sudo install -m 0600 ai-bots/provider.env.example /etc/ctfbox-ai-bots/provider.env
sudoedit /etc/ctfbox-ai-bots/provider.env
```

文件内容：

```text
OPENAI_API_KEY=your-private-key
OPENAI_BASE_URL=https://your-provider.example/v1
OPENAI_MODEL=your-model-name
```

不要把真实 Key 写入仓库、Shell 历史、Issue 或日志。API 必须兼容 `/chat/completions`。

## 安装 systemd 服务

以下命令假设仓库部署在 `/opt/ctfbox-lab`：

```bash
sudo install -m 0644 ai-bots/ctfbox-ai-bots.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl disable ctfbox-ai-bots.service
```

服务默认保持禁用，避免宿主机重启后意外开始调用 API。若使用其他部署目录，请先同步修改 unit 中的 `WorkingDirectory` 和 `ExecStart`。

## 验证

不加载 Key、不调用模型的单元测试与 VM 边界预检：

```bash
python3 -m unittest discover -s ai-bots/tests -v
cd ai-bots
python3 runner.py --config config.json --preflight
```

Provider 最小响应测试会真实调用一次 API，只在你明确希望消耗额度时运行：

```bash
set -a
. /etc/ctfbox-ai-bots/provider.env
set +a
python3 runner.py --config config.json --provider-smoke
unset OPENAI_API_KEY OPENAI_BASE_URL OPENAI_MODEL
```

## 控制

```bash
cd /opt/ctfbox-lab/ai-bots
./botctl.sh status
./botctl.sh start
./botctl.sh stop
./botctl.sh logs 200
```

新比赛开始前先停止服务，再清空上一场对话和 API 计数：

```bash
./botctl.sh stop
./botctl.sh reset-state
```

`reset-state` 只删除 `state/team-*.json`，不会清理比赛数据库或队伍 VM。

## 暂停态集成验证

`integration_check.py` 只供管理员在隔离实验环境使用。它要求 Gameserver 和 AI 服务均已停止，短暂解锁路由，让 `vm2` 对 `vm1` 的三个最新测试 Flag 执行攻击，在内存中与裁判数据库比对，并在 `finally` 中重新锁网。它不提交 Flag、不调用模型：

```bash
cd /opt/ctfbox-lab
python3 ai-bots/integration_check.py
```

运行后应看到 `"ok":true`、`"recovered_flags":3` 和 `"network_relocked":true`。测试会向服务写入正常业务数据，正式开赛前仍应恢复干净快照。
