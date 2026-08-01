# 比赛日操作手册

下面的顺序适合“一名真人 + 三支 AI 队伍”的本地模拟赛。

## 赛前检查（不会开始计时）

1. 确认 CTFBox 基础容器和四个 VM 正常；
2. 确认 Team 1 WireGuard 可以连接；
3. 将网络保持在 `lock`，让真人只能访问己方服务；
4. 保持 Gameserver 和 `ctfbox-ai-bots.service` 停止；
5. 运行 AI Bot `--preflight`，它只检查 VM 边界，不调用模型；
6. 确认所有服务的 Checker 在基线状态下可通过；
7. 清空上一场 Bot 状态，恢复四队干净快照或重新创建环境。

AI 预检：

```bash
cd /opt/ctfbox-lab/ai-bots
python3 runner.py --config config.json --preflight
```

## 正式开赛

建议按以下顺序操作，避免 Bot 在旧轮次或脏环境中提前行动：

```bash
# 1. 确认 AI Bot 尚未运行
sudo systemctl stop ctfbox-ai-bots.service

# 2. 启动或重置 CTFBox Gameserver，观察第 0 轮 Checker 正常
cd /opt/ctfbox-lab
./run.py start

# 3. 开放队伍间比赛网络
./run.py compose exec router ctfroute unlock

# 4. 启动三支 AI 对手
sudo systemctl start ctfbox-ai-bots.service
```

此后 Gameserver 每 `tick_time` 秒推进一轮，轮换 Flag 并计算 SLA。AI Bot 默认前两轮只防守，从第 2 轮开始允许攻击其他实验队伍。

## 真人队伍每轮要做什么

1. 检查己方 Web、Pwn 服务和 Checker 状态；
2. 审计源码、日志和进程，定位漏洞；
3. 做最小修补并立即复测正常功能；
4. 编写可重复运行的 Exploit；
5. 对 `10.60.2.1`～`10.60.4.1` 批量攻击；
6. 提取并及时提交当前有效 Flag；
7. 观察失分、异常请求和服务波动，更新防守策略。

不要删除服务、Flag 存储或 Checker 所需接口。AWD 的目标是同时维持 SLA 和阻止对方获取 Flag。

## 提交 Flag

在比赛 VPN 内，把获取到的 Flag 以 JSON 数组提交到 Gameserver：

```python
import os
import json
import urllib.request

flags = ["AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="]
request = urllib.request.Request(
    "http://10.10.0.1:8080/flags",
    data=json.dumps(flags).encode(),
    method="PUT",
    headers={
        "Content-Type": "application/json",
        "X-Team-Token": os.environ["TEAM_TOKEN"],
    },
)
print(urllib.request.urlopen(request, timeout=10).read().decode())
```

运行前在自己的受控终端设置 `TEAM_TOKEN`。不要把真实 Token 写进脚本、Git、截图或 Writeup。Flag 会过期，获取后应尽快提交；重复、己方、过期或格式错误的 Flag 不会产生正常攻击得分。

Flag ID 接口位于：

```text
http://10.10.0.1:8081/flagIds
```

排行榜的 Rules 页面也包含当前比赛参数对应的提交示例和计分说明。

## 观察 AI Bot

```bash
cd /opt/ctfbox-lab/ai-bots
./botctl.sh status
./botctl.sh logs 200
```

JSONL 运行记录位于 `ai-bots/logs/`，对话和调用计数位于 `ai-bots/state/`。两者均被 Git 忽略，但仍可能包含攻击命令、Flag 或服务输出，不应公开。

## 暂停比赛

```bash
sudo systemctl stop ctfbox-ai-bots.service
cd /opt/ctfbox-lab
./run.py compose exec router ctfroute lock
```

仅停止 AI Bot 不会停止 Tick；如果要冻结计分，还需停止 Gameserver。恢复时应先确认当前轮次和网络阶段，再启动 Bot。

## 结束比赛

```bash
sudo systemctl stop ctfbox-ai-bots.service
cd /opt/ctfbox-lab
./run.py compose exec router ctfroute lock
./run.py stop
```

保存需要的排行榜截图、日志、补丁和 Writeup。下一场前，在 AI 服务停止状态下执行：

```bash
cd /opt/ctfbox-lab/ai-bots
./botctl.sh reset-state
```

如果希望完全回到相同基线，应同时恢复各队干净快照或重建 VM，并清理上一场 Gameserver 数据。

## 当前验证状态

- CTFBox 四队、三个 Checker 计分项和第 0 轮基线已经验证；
- AI Runner 单元测试、VM 边界预检和 Provider 最小响应测试已经验证；
- 完整的“模型决策 → 执行攻击 → 获取 Flag → 提交计分”比赛链路应在正式开赛前用隔离测试轮再验证一次。

这项说明必须保留：Provider 能返回合法 JSON，不等于模型一定能稳定发现并利用所有漏洞。
