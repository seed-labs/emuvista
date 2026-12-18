# AgentSoul V0.1 接入指南

`AgentSoul.update` 接收当前时间和新增信息，维护情景、记忆、情绪与需求，返回一段供决策模型参考的中文文本。E99 再调用 `decision.choose` 决定行动或等待。执行框架只接收行动目标。

## E99

居民容器在构建时安装依赖，宿主机无须安装 AgentSoul。若 Docker 无法访问 Hugging Face，可在仓库根目录执行以下命令，提前为所有居民下载一份只读模型。请在编译 E99 **之前**完成下载。

```sh
python3 -m venv AgentSoul/.runtime/venv
AgentSoul/.runtime/venv/bin/python -m pip install -r AgentSoul/requirements.txt
FASTEMBED_CACHE_PATH="$PWD/AgentSoul/.runtime/models" HF_HUB_DISABLE_XET=1 HF_HUB_DOWNLOAD_TIMEOUT=180 \
  AgentSoul/.runtime/venv/bin/python -c 'from fastembed import TextEmbedding; TextEmbedding("BAAI/bge-small-zh-v1.5")'
```

编译时检测到模型后，每个容器只读挂载同一份权重。请保留目录直到仿真结束。居民的记忆和会话各自独立。未检测到模型时由 Docker 在构建阶段下载。详见[接入说明](../docs/agent-service/agentsoul-integration.md)。

## 安装

在 `AgentSoul/` 目录下运行 `python -m pip install -r requirements.txt`。以下示例假定 `AgentSoul/` 的父目录在 Python 搜索路径中。若作为子包接入，请按仓库目录调整导入路径。

默认向量模型为 `BAAI/bge-small-zh-v1.5`，首次写入事件时可能需要联网下载。离线部署请提前缓存模型。

## 调用

每个智能体创建一个实例，后续各轮复用。框架提供的 `llm` 需支持同步方法 `generate_json(messages, *, schema=None)`，按给定结构返回 Python 字典。

```python
from AgentSoul import AgentSoul

soul = AgentSoul(llm=llm)

# 收到外部通知
prompt = soul.update(time="08:00", result={
    "source": "chat",
    "type": "message",
    "person": "Bob",
    "text": "我是 Bob，点心我来买，预算不超过 20 元。",
    "event_id": "msg-17"
})

# 下一轮传入工具返回
prompt = soul.update(time="08:05", result={
    "tool": "payment.status",
    "result": {"order_id": "Q312", "status": "failed", "amount": 18, "reason": "余额不足"}
})

# 无新消息时也可以推进时间
prompt = soul.update(time="09:00", result=None)
```

## 接口约定

- **time** 为当前模拟时间。单日可用 `HH:MM`，跨日用完整 ISO 日期时间，按时间顺序调用。
- **result** 可传一条通知、工具返回或同一轮的记录列表。框架负责去重。传递工具结果时请保留原始业务编号、操作方向等可用信息，便于区分相似事件。来信已知发送人时传入 `person`，未知时省略，由模型从正文判断。
- **prompt** 为字符串，包含当前情景、已有的相关人物印象和当前状态。每轮替换上次的参考文本。更新中途失败可用原时间和原输入重试，成功后不重复调用。
