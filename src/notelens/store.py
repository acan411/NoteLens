"""把「笔记 + 卡片」保存到磁盘。

每上传一张图片，就在 outputs/ 下新建一个子目录，里面固定两个文件：
    note.md     人类可读的 Markdown 笔记（含标题、概括、正文、卡片）
    cards.jsonl 机器可读的卡片，每行一个 JSON（一行 = 一张卡）
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any


def save_result(result: dict[str, Any], source_filename: str, output_root: Path) -> Path:
    """保存一份生成结果，返回这次新建的目录路径（方便网页提示"已保存到 xxx"）。"""
    output_root.mkdir(parents=True, exist_ok=True)

    now = datetime.now()
    # 目录名 = 时间戳 + 6 位随机串。加随机串是为了同一秒内连续上传两次时不会互相覆盖。
    job_dir = output_root / f"{now.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    job_dir.mkdir(parents=True, exist_ok=False)

    # 只保留文件名本身，去掉用户上传时可能带的路径（如 ..\..\xxx.jpg），防止写入意外位置
    safe_source = Path(source_filename or "未命名图片").name

    note_path = job_dir / "note.md"
    cards_path = job_dir / "cards.jsonl"

    # encoding="utf-8" 必须写：否则 Windows 默认编码可能把中文写乱
    note_path.write_text(_render_markdown(result, safe_source, now), encoding="utf-8")
    cards_path.write_text(_render_cards_jsonl(result.get("cards") or []), encoding="utf-8")

    return job_dir


def _render_markdown(result: dict[str, Any], source_filename: str, now: datetime) -> str:
    """拼出 note.md 的完整内容。"""
    title = result.get("title") or "未命名笔记"
    lines: list[str] = [f"# {title}", ""]

    # 引用块：记录来源图片和生成时间，方便以后回溯
    lines.append(f"> 来源图片：{source_filename} · 生成时间：{now.strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append("")

    summary = (result.get("summary") or "").strip()
    if summary:
        lines.append(f"**一句话概括**：{summary}")
        lines.append("")

    note_md = (result.get("note_md") or "").strip()
    if note_md:
        lines.append(note_md)
        lines.append("")

    # 笔记正文下面是复习卡片，用一条分割线和正文隔开
    cards = result.get("cards") or []
    lines.append("---")
    lines.append("")
    lines.append(f"## 复习卡片（共 {len(cards)} 张）")
    lines.append("")

    if not cards:
        lines.append("_本次没有生成卡片。_")
        lines.append("")

    for index, card in enumerate(cards, start=1):
        lines.append(f"### 卡片 {index}：{card.get('question', '')}")
        lines.append("")
        lines.append(str(card.get("answer", "")))
        lines.append("")
        tags = card.get("tags") or []
        evidence = card.get("evidence") or ""
        if tags:
            lines.append(f"- 标签：{'、'.join(str(t) for t in tags)}")
        if evidence:
            lines.append(f"- 依据：{evidence}")
        if tags or evidence:
            lines.append("")

    # rstrip() 去掉末尾多余空行，再统一补一个换行，保证文件以换行结尾
    return "\n".join(lines).rstrip() + "\n"


def _render_cards_jsonl(cards: list[dict[str, Any]]) -> str:
    """拼出 cards.jsonl 的内容：每行一个 JSON 对象，字段固定为四个。"""
    lines: list[str] = []
    for card in cards:
        row = {
            "question": str(card.get("question", "")),
            "answer": str(card.get("answer", "")),
            "tags": [str(t) for t in (card.get("tags") or [])],
            "evidence": str(card.get("evidence", "")),
        }
        # ensure_ascii=False：中文原样输出，而不是变成 \uXXXX
        lines.append(json.dumps(row, ensure_ascii=False))
    if not lines:
        return ""  # 没有卡片就写空文件
    return "\n".join(lines) + "\n"
