"""本地轻量预测引擎：DLinear / NLinear / 相似历史曲线回退、模型仓库与最新数据获取。

不依赖 PyTorch 等深度学习框架，使用 NumPy 闭式岭回归即可在本机训练和推理。
"""
from __future__ import annotations
