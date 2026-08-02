# 部署与配置

本文以四队单人训练模式为例：Team 1 是真人队伍，Team 2～4 是 AI 或静态目标。所有攻击只能发生在你拥有或获得授权的隔离环境中。

## 1. 准备宿主机

推荐使用干净的 x86_64 Ubuntu 22.04/24.04。安装 Docker Engine、Compose Plugin、Git、Python 3 和 WireGuard 客户端，并确认：

```bash
docker version
docker compose version
python3 --version
```

Incus 运行器涉及特权容器和嵌套 Docker。请使用一次性虚拟机或独立训练主机，不要与生产服务或重要个人项目共享宿主机。

## 2. 创建比赛配置

```bash
cp config.example.json config.json
```

至少修改以下字段：

- `server_addr`：参赛电脑能够访问的 Ubuntu 地址，不能保留示例地址 `192.0.2.10`；
- `gameserver_token`：管理凭据，使用随机长字符串；
- `teams[].token`：每队各自不同的随机长字符串；
- `tick_time`：底层 Checker/计分 Tick，单人训练推荐 300 秒；
- `flag_expire_ticks`：Flag 有效轮数，单人训练推荐 4，即有效 20 分钟；
- `start_time`、`end_time`：正式比赛可以使用 ISO 时间；熟悉环境时保持 `null`，由人工控制 Gameserver；
- `max_vm_cpus`、`max_vm_mem`：根据主机资源调整。

可用下面的命令生成随机 Token，再手动填入配置：

```bash
python3 -c 'import secrets; print(secrets.token_urlsafe(32))'
```

`config.json` 已被忽略，不会正常进入 Git。

## 3. 启动 CTFBox

```bash
./run.py start
./run.py status
./run.py listvms
```

首次构建时间取决于网络和磁盘性能。启动完成后访问：

```text
http://SERVER_IP:8088
http://SERVER_IP:4040
```

防火墙只需向可信训练网络开放所需端口。不要把漏洞服务、Docker API、Incus API 或 SSH 管理口直接暴露到公网。

## 4. 连接 Team 1

启动后会生成 WireGuard 配置。将 Team 1 的配置安全复制到参赛电脑，然后导入 WireGuard 客户端。配置内含私钥，不要发到聊天记录、Issue 或 GitHub。

连接后，Team 1 的比赛地址通常为 `10.60.1.1`，其他三队通常为：

```text
10.60.2.1
10.60.3.1
10.60.4.1
```

网络处于 `lock` 时只能访问己方；`unlock` 后才允许队伍间通信。

也可以由管理员直接进入某个 VM：

```bash
./run.py vmshell 1
```

使用 `python3 run.py vmshell --help` 查看当前版本的完整参数。

## 5. 网络阶段

```bash
./run.py compose exec router ctfroute freeze
./run.py compose exec router ctfroute lock
./run.py compose exec router ctfroute unlock
```

- `freeze`：队伍不能访问 Vulnbox；
- `lock`：每队只能访问己方 Vulnbox，适合赛前审计；
- `unlock`：允许访问其他队伍，正式攻防开始。

配置了 `start_time`、`end_time` 和 `grace_time` 后，Gameserver 会按时间自动切换网络阶段。

推荐使用调度脚本生成统一时间，避免手写时区或暂停后跳轮：

```bash
# 只预览，不修改配置
python3 scripts/schedule_match.py --config config.json

# 写入：60 分钟 Grace、180 分钟正式攻防、5 分钟 Tick、Flag 有效 4 Tick
python3 scripts/schedule_match.py \
  --config config.json \
  --grace-minutes 60 \
  --duration-minutes 180 \
  --tick-seconds 300 \
  --flag-expire-ticks 4 \
  --write
```

脚本只输出比赛时间和非敏感参数，不输出队伍 Token。正式启动前必须配合全新计分数据库；不要对进行中的比赛改写时间。

## 6. 停止与清理

暂停环境：

```bash
./run.py stop
```

彻底清理比赛数据库、生成数据和 WireGuard 配置：

```bash
./run.py clear
```

`clear` 是破坏性操作。执行前保存需要的日志、Writeup 和补丁。不要把该命令用于承载其他项目的 Docker Compose 工程。

## 7. 常见问题

### 排行榜打不开

检查 Gameserver 是否运行以及 `gameserver_exposed_port` 是否被防火墙允许：

```bash
./run.py status
docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'
```

### VPN 已连接但不能访问目标

确认 `server_addr` 可达、UDP 端口开放，并确认路由当前不是 `freeze`。赛前 `lock` 阶段无法访问别队是预期行为。

### Checker 连续失败

先确认服务容器仍在运行，再检查该服务的 Checker 日志。修补时不要修改 Checker 依赖的正常接口和数据格式；能防住漏洞但破坏业务接口仍会损失 SLA。

### Apple Silicon 能否直接部署

客户端可以是 Apple Silicon Mac，但完整服务端更推荐 x86_64 Ubuntu 虚拟机。项目包含旧版本服务镜像和嵌套容器组件，直接在 ARM Docker Desktop 上可能遇到镜像架构、网络能力及嵌套虚拟化问题。
