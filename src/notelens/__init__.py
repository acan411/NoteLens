"""NoteLens（笔记镜）：把一张笔记 / 板书 / 截图，变成结构化 Markdown 笔记和复习卡片。

整个项目只做一件事：
    图片（jpg/png/webp） → 通义视觉模型（qwen3-vl-plus） → note.md + cards.jsonl

模块分工（建议按这个顺序阅读）：
    config.py   读配置、读 API Key
    extract.py  调模型、解析模型返回的 JSON（核心）
    store.py    把结果写到 outputs/ 目录
    webapp.py   网页后端（FastAPI）
"""

__version__ = "0.1.0"
