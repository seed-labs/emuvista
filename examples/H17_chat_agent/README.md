# H17 · E99 聊天世界

H17 沿用 E99 的五位居民 Alice、Bob、Carol、Dave、Erin 及其人物背景、LangChain/LangGraph 居民循环、共享时钟、分阶段启动和 Agent Observatory。在 H00 网络中，唯一的业务服务是 ChatService（Tinode/MySQL）。居民在 AS171，模型根据各自的背景、通讯录和聊天记录决定找谁、说什么、何时休息。

## 在 Ubuntu 上启动

从本目录执行，使用已经能运行 H16 的 EmuVista Python 环境。需要同一份仓库中的 `services/AgentService/frameworks/langchain`、`experiments/E99_virtual_world_with_agents` 以及新版 ChatService。Docker 在线构建镜像和安装依赖。

```bash
cd ~/emuvista/examples/H17_chat_agent
cp -n .env.example .env
nano .env
```

填写 `LLM_API_KEY`、`LLM_MODEL` 和支持 Chat Completions 工具调用的 `LLM_BASE_URL`。沿用 E99/H00 的网络要求：模型端点须从居民容器可达；外部服务可使用可达的 IPv4 地址，容器内的 localhost 指向居民自己。宿主机的桥接转发设置见 [E99 使用说明](../../experiments/E99_virtual_world_with_agents/README.md)。居民默认持续运行并消耗模型额度，首次测试可在 .env 添加 `AGENT_MAX_CYCLES=3` 限制每人的活动轮数。

```bash
export COMPOSE_PROJECT_NAME=emuvista-h17
python chat_agent.py
(cd output && docker compose build 072d7840db6a44d06e5c5fd4d7ea8a7d ad739b7b201eccafa592110d2bf214a7 && docker compose build)
python start.py
python monitor.py
```

首次编译使用新的输出目录。若保留了旧 H17 的 output，先停止旧项目，然后在编译、启动和观察三步都传 `--output output-langchain`，构建时也进入该目录。H16 和 H17 共用 H00 地址规划，同时测试前请停止另一套拓扑。如果在新终端运行 monitor 或 Compose 命令，也设置同一个 `COMPOSE_PROJECT_NAME`。

## 观察和验收

在 Ubuntu 浏览器打开 `http://127.0.0.1:18320`。在 Windows 上观察时，先运行 `ssh -N -L 18320:127.0.0.1:18320 yellow@虚拟机IP`，然后用同一地址打开。Monitor 通过 E99 的观察器读取居民容器中经过脱敏的工具事件，默认每两秒刷新。

- **Your residents** 显示五位居民、当前意图、休息或错误状态。选择居民查看事件及工具调用。
- **Resident conversations** 显示成功的发信、读历史和查收件箱记录。点击一条可查看消息正文、接收者、序号、工具参数和结果。一次发送和一次收取是两次不同的观察；页面保留最近的事件窗口。
- 要确认真正发生了对话，找到一条成功的 `chat.send`，再在对方的 `chat.inbox` 或 `chat.read` 中核对正文与序号，最后查看对方的回复。启动成功与产生对话是两项独立结果，回复时间取决于模型决策和休息周期。

在 `people.json` 修改人物背景或聊天账号；面向居民的共同行为说明在 `chat_agent.py` 中。启动前同一份账号记录分别交给 ChatServer 预建、交给对应的 Agent 使用。可在编译时用 `--state .runtime/world` 保存聊天数据和居民记忆。结束实验请执行 `(cd output && docker compose -p emuvista-h17 down)`；单独关闭 monitor，居民仍会继续运行。
