"""离线测试：不联网、不消耗 token，只验证「解析模型输出 / 校验图片 / 保存文件 / 读 .env」这些纯逻辑。

运行方式（在 NoteLens 目录下）：
    uv run pytest
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

# 让测试代码能直接 import src/notelens 里的模块（pyproject.toml 里也配置了 pythonpath，这里再兜底一次）
SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from notelens.config import _parse_env_file
from notelens.extract import MAX_IMAGE_BYTES, ExtractError, parse_model_output, validate_image
from notelens.store import save_result

# 一份"标准答案"格式的模型输出，供多个用例复用
GOOD = {
    "title": "过拟合与正则化",
    "summary": "介绍过拟合的成因与三种常见对策。",
    "note_md": "## 过拟合\n- 训练集好、测试集差\n\n## 对策\n- 增加数据",
    "cards": [
        {
            "question": "什么是过拟合？",
            "answer": "训练集表现好、测试集明显变差。",
            "tags": ["机器学习"],
            "evidence": "训练集表现很好，测试集表现明显变差",
        },
        {
            "question": "L2 正则化在损失函数里加了什么？",
            "answer": "λ·||w||²",
            "tags": ["正则化"],
            "evidence": "加入 λ·||w||²",
        },
    ],
}


def test_parse_plain_json():
    """模型直接输出标准 JSON：正常解析。"""
    result = parse_model_output(json.dumps(GOOD, ensure_ascii=False))
    assert result["title"] == "过拟合与正则化"
    assert result["note_md"].startswith("## 过拟合")
    assert len(result["cards"]) == 2
    assert result["cards"][0]["tags"] == ["机器学习"]


def test_parse_fenced_json():
    """模型把 JSON 包在 ```json ... ``` 里：也能解析。"""
    text = "```json\n" + json.dumps(GOOD, ensure_ascii=False) + "\n```"
    result = parse_model_output(text)
    assert result["title"] == "过拟合与正则化"


def test_parse_json_with_surrounding_text():
    """模型在 JSON 前后加了寒暄：截取 { 到 } 之间的内容也能解析。"""
    text = "好的，以下是整理结果：\n" + json.dumps(GOOD, ensure_ascii=False) + "\n希望对你有帮助。"
    result = parse_model_output(text)
    assert len(result["cards"]) == 2


def test_parse_normalizes_and_drops_bad_cards():
    """缺字段、tags 写成字符串、混入坏卡片时：自动修正和过滤，而不是直接崩溃。"""
    messy = {
        # 故意不写 title
        "summary": "  一句话概括  ",
        "note_md": "正文",
        "cards": [
            {"question": "Q1", "answer": "A1", "tags": "数学，优化; 梯度"},
            {"question": "只有问题没有答案"},
            "我不是字典",
            {"question": "", "answer": "空问题"},
        ],
    }
    result = parse_model_output(json.dumps(messy, ensure_ascii=False))
    assert result["title"] == "未命名笔记"          # 缺省标题
    assert result["summary"] == "一句话概括"        # 首尾空格被去掉
    assert len(result["cards"]) == 1               # 只留下 1 张合格卡片
    assert result["cards"][0]["tags"] == ["数学", "优化", "梯度"]
    assert result["cards"][0]["evidence"] == ""    # 缺 evidence 时补空字符串


def test_parse_invalid_raises():
    """完全不是 JSON，或笔记和卡片都为空：抛出 ExtractError（带中文原因）。"""
    with pytest.raises(ExtractError):
        parse_model_output("抱歉，我看不清这张图片。")
    with pytest.raises(ExtractError):
        parse_model_output("")
    with pytest.raises(ExtractError):
        parse_model_output('{"title": "空结果", "note_md": "", "cards": []}')


def test_validate_image():
    """图片校验：格式、空内容、大小上限。"""
    assert validate_image("note.JPG", b"fake-bytes") == "image/jpeg"   # 扩展名大小写不敏感
    assert validate_image("a.png", b"x") == "image/png"

    with pytest.raises(ExtractError):
        validate_image("note.gif", b"x")          # 不支持的格式
    with pytest.raises(ExtractError):
        validate_image("note.png", b"")           # 空内容
    with pytest.raises(ExtractError):
        validate_image("big.jpg", b"x" * (MAX_IMAGE_BYTES + 1))  # 超过 8MB


def test_save_result(tmp_path):
    """保存到临时目录：生成 note.md 和 cards.jsonl，字段和内容符合约定。"""
    result = parse_model_output(json.dumps(GOOD, ensure_ascii=False))
    job_dir = save_result(result, r"D:\somewhere\板书.jpg", tmp_path)

    note = (job_dir / "note.md").read_text(encoding="utf-8")
    assert note.startswith("# 过拟合与正则化")
    assert "来源图片：板书.jpg" in note        # 只保留文件名，不保留整条路径
    assert "### 卡片 1：什么是过拟合？" in note

    lines = (job_dir / "cards.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    first = json.loads(lines[0])
    assert set(first.keys()) == {"question", "answer", "tags", "evidence"}
    assert first["question"] == "什么是过拟合？"


def test_parse_env_file(tmp_path):
    """.env 解析：忽略注释和空行，去掉成对引号，等号后面的内容原样保留。"""
    env = tmp_path / ".env"
    env.write_text(
        '# 这是注释\n\nDASHSCOPE_API_KEY=sk-test-123\nOTHER="quoted value"\nBAD_LINE\n',
        encoding="utf-8",
    )
    values = _parse_env_file(env)
    assert values == {"DASHSCOPE_API_KEY": "sk-test-123", "OTHER": "quoted value"}
    assert _parse_env_file(tmp_path / "不存在.env") == {}
