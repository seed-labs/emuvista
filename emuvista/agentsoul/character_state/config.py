"""状态参数（StateConfig）统一时间演化所需的配置。

核心问题
    哪些参数决定感受随时间变化的速度？

模块作用
    为情绪衰减和各项需求的时间计算提供不可变参数。


一、输入示例

    config = StateConfig(emotion_half_life=1, social_growth=0.1)


二、方法与处理流程

    StateConfig.__post_init__() 在创建时检查每个参数
        ├── 拒绝非数值和无穷值
        ├── 情绪基线必须是 0–5 的整数
        └── 时间参数为正数，社交增长速度允许为零


三、输出示例

    得到已校验配置。例如 config.emotion_half_life == 1，config.social_growth == 0.1。


四、关键设计说明

    时间计算以小时为单位。默认参数用于当前模型，实际调整应结合实验。
"""

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class StateConfig:
    emotion_baseline: int = 0
    emotion_half_life: float = 1
    wake_tau: float = 20
    sleep_tau: float = 2
    meal_scale: float = 5
    meal_shape: float = 2
    social_growth: float = 0.1
    initial_hunger: float = 0
    min_sleep_fatigue: float = 1
    natural_wake_fatigue: float = 0.05

    def __post_init__(self):
        for key, value in vars(self).items():
            if type(value) not in (float, int) or not math.isfinite(value):
                raise ValueError(f"{key} 需要有限数值")
            if key == "emotion_baseline":
                if type(value) is not int or not 0 <= value <= 5:
                    raise ValueError(f"{key} 应为 0–5 的整数")
            elif key == "initial_hunger":
                if not 0 <= value <= 5:
                    raise ValueError("initial_hunger 应在 0–5 之间")
            elif value < 0 or (value == 0 and key != "social_growth"):
                raise ValueError(f"{key} 的参数无效")
        if not self.natural_wake_fatigue < self.min_sleep_fatigue < 5:
            raise ValueError("自然醒阈值必须低于入睡门槛，且入睡门槛须小于 5")
