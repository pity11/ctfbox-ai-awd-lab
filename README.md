# CTFBox AI AWD Lab

一个面向个人和小型团队的 Attack/Defense（AWD）训练环境：一支真人队伍对抗三支由 OpenAI-compatible API 驱动的虚拟队伍。

本项目是 [domysh/CTFBox](https://github.com/domysh/CTFBox) 的派生版本，当前基于上游提交 `ab08f4a`。CTFBox 本身最初派生自 [OASIS](https://github.com/TheRomanXpl0it/Oasis)。本仓库保留上游的 AGPL-3.0 许可证和署名，不是从零开发的独立赛事平台。

> 仅用于你拥有或明确获准使用的隔离训练网络。示例服务故意包含漏洞，不要部署到公网，也不要把不可信选手直接放到承载重要业务的宿主机上。

## 它能模拟什么

- Gameserver 按 Tick 生成、写入、读取和验证动态 Flag；
- 服务可用性（SLA）、攻击得分、Flag 过期和排行榜；
- 四支相互隔离的 Incus 虚拟队伍及 WireGuard 比赛网络；
- `freeze`、`lock`、`unlock` 三种比赛网络阶段；
- 示例 Web、Pwn 服务及其 Checker；
- Team 1 由真人操作，Team 2～4 可由三种不同策略的 LLM Bot 操作。
- 三个内置漏洞均带确定性攻击兜底，避免模型只防守而长期没有真实失分。

它不是完整复刻真实赛场：虚拟对手仍受模型能力、提示词和工具边界限制，默认也不包含流量回放、WAF 管理台或真人临场策略变化。

## 推荐环境

- x86_64 Ubuntu 22.04/24.04 虚拟机或独立主机；
- Docker Engine 与 Docker Compose Plugin；
- Python 3.10+；
- 最低 4 vCPU、8 GB RAM、40 GB 磁盘；推荐 8 vCPU、16 GB RAM；
- 宿主机支持 WireGuard UDP 入站和嵌套容器所需能力。

macOS（包括 Apple Silicon）建议在 Parallels/UTM 中运行一台 x86_64 Ubuntu，再在 Ubuntu 内部署本项目。不要把训练靶场与重要项目放在同一个无隔离宿主环境中。

## 快速开始

```bash
git clone https://github.com/pity11/ctfbox-ai-awd-lab.git
cd ctfbox-ai-awd-lab

cp config.example.json config.json
# 修改 server_addr、所有 token、资源限制和比赛时间
$EDITOR config.json

./run.py start
```

常用入口：

```text
http://SERVER_IP:8088  Gameserver / 排行榜
http://SERVER_IP:4040  选手凭据分发
UDP 55100              WireGuard（由示例配置决定）
```

生成的 `config.json`、WireGuard 私钥、运行数据和 AI 状态均被 `.gitignore` 排除。不要强制提交这些文件。

完整部署、AI Provider、比赛启停和故障排查参见：

- [部署与配置](docs/DEPLOYMENT.zh-CN.md)
- [比赛日操作手册](docs/MATCH-GUIDE.zh-CN.md)
- [AI 虚拟队伍](ai-bots/README.md)
- [安全与公开发布检查](SECURITY.md)

## 无 AI 模式

AI Bot 是独立扩展，不启用它时 CTFBox 仍可正常运行。Team 2～4 会作为静态目标队伍：Checker 继续维护它们的 Flag 和 SLA，但它们不会主动攻击或修补。

## 项目改动

相对上游，本分支主要增加：

- 三支受边界约束的 LLM AWD Bot；
- 适合国内网络环境的镜像源、npm、PyPI、APT 和 Go Proxy 调整；
- Docker-in-Incus 的 `vfs` 存储适配；
- 单人四队训练配置模板和中文操作文档。

## 许可证与署名

本项目依照 [GNU Affero General Public License v3.0](LICENSE) 发布。修改并通过网络向用户提供该软件时，请遵守 AGPL-3.0 对应源代码提供义务，并保留上游作者与项目来源说明。

修改说明与来源另见 [NOTICE](NOTICE)。

上游与设计参考：

- [domysh/CTFBox](https://github.com/domysh/CTFBox)
- [TheRomanXpl0it/Oasis](https://github.com/TheRomanXpl0it/Oasis)
- [CyberChallenge A/D rules](https://ad.cyberchallenge.it/rules)
- [CINI Cybersecurity National Lab](https://cybersecnatlab.it/)

本软件不提供任何担保，详见 AGPL-3.0。
