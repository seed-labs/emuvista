"""后台整理（ConsolidationScheduler）在一轮输出生成后决定是否提炼记忆。

核心问题
    前台要及时返回，语义整理何时开始，忙碌或失败时怎样处理？

模块作用
    按宿主传入的模拟时间触发整理。一个居民最多运行一个整理任务。


一、输入示例

    起点 08:00，测试间隔 300 秒，08:05 有一条待整理情节 m1。
    运行时默认间隔为 1800 秒，由 Cognition 传入。


二、方法与处理流程

    __init__() 记录间隔并创建单工作线程的执行器
    schedule(now, stamp, log, tracing=...) 在每轮末尾检查
        ├── 上一批仍运行 → 记录 running，直接返回
        ├── 上一批完成 → 收取结果，失败时允许重试
        ├── 未到期且无需重试 → 返回
        └── 到期或重试 → Memory.prepare_consolidation() 固定本批数据
            ├── 无变化且无需快照 → 记录 no_changes
            └── _submit() 提交任务并记录 scheduled
                └── _run_batch() 在后台整理，独立返回 completed 或 failed


三、输出示例

    08:05 的 log["consolidation"] 为
    {"status": "scheduled", "time": "08:05", "changed_ids": ["m1"]}
    回放在下一轮前等待任务完成，08:06 收到的 consolidation_result 含 written_ids = ["s1"]。


四、关键设计说明

    只在 update 时检查时间。宿主不送新轮次就不会独立定时触发。后台完成的实际时刻取决于模型和磁盘。
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta


# 与前台共用认知层日志通道，宿主只订阅一个名称就能监控整轮任务。
logger = logging.getLogger(f"{__package__}.cognition")


class ConsolidationScheduler:
    def __init__(self, memory, interval_seconds):
        self.memory = memory
        self.interval = timedelta(seconds=interval_seconds)
        self.last_check = None
        self.job = None
        self._scheduled_at = None
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="soul-memory")

    def _run_batch(self, batch, stamp, tracing):
        """后台使用独立记录，不能回头修改宿主已收到的 trace。"""
        details = {"time": stamp}
        try:
            self.memory.consolidate(now=stamp, batch=batch, trace=details if tracing else None)
            details["status"] = "completed"
        except Exception as exc:
            details.update(status="failed", error=type(exc).__name__, message=str(exc))
            logger.warning("后台记忆整理失败，下一轮重试 (%s)", type(exc).__name__)
        return details

    def schedule(self, now, stamp, log, *, tracing):
        """只在提示词生成后检查。忙时不排队，失败后下轮重试。"""
        log["consolidation"] = None
        retry = False
        if self.job is not None:
            if not self.job.done():
                log["consolidation"] = {"status": "running", "time": self._scheduled_at}
                return
            completed = self.job.result()
            log["consolidation_result"] = completed
            retry = completed["status"] == "failed"
            self.job = None
        if not retry and now - self.last_check < self.interval:
            return

        batch = self.memory.prepare_consolidation()
        ids = [u.id for u in batch.changes]
        if ids or self.memory.snapshot_dir is not None:
            if not self._submit(batch, stamp, ids, log, tracing):
                return
        else:
            log["consolidation"] = {"status": "no_changes", "time": stamp, "changed_ids": []}
        self.last_check = now

    def _submit(self, batch, stamp, ids, log, tracing):
        try:
            self.job = self._executor.submit(self._run_batch, batch, stamp, tracing)
        except RuntimeError as exc:
            # 前台已经完成，后台启动失败不能要求宿主再次投递同一条消息。
            log["consolidation"] = {"status": "failed", "time": stamp, "error": str(exc)}
            logger.warning("未能启动记忆整理，保留待整理事件")
            return False
        self._scheduled_at = stamp
        log["consolidation"] = {"status": "scheduled", "time": stamp, "changed_ids": ids}
        return True
