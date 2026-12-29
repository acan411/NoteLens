"""核心模块：把一张图片交给通义视觉模型，拿回「Markdown 笔记 + 复习卡片」。

流程只有两步：
    第 1 步：POST 到通义 OpenAI 兼容接口，消息里带上 base64 图片 + 提示词
    第 2 步：把模型返回的文本解析成 JSON，并做字段校验

为了零基础也能读懂，这里尽量少用技巧，关键步骤都写了注释。
"""

from __future__ import annotations

import base64
import json
import re
import time
from pathlib import Path
from typing import Any

import httpx

from notelens.config import AppConfig

# 允许的图片后缀 → 对应 MIME 类型（告诉服务器这是什么格式的图片）
ALLOWED_IMAGE_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}

# 单张图片大小上限：8MB。图片需要先转成 base64 再发送，base64 大约会膨胀 1/3，
# 太大的图片既慢又容易被接口拒绝。
MAX_IMAGE_BYTES = 8 * 1024 * 1024


class ExtractError(Exception):
    """业务错误：消息是写给用户看的中文，网页会直接把它显示成红色提示。"""


# 系统提示词（告诉模型"你是谁、要输出什么格式"）
# 单独放在模块顶部，方便你以后只改这一处来调整笔记风格。
SYSTEM_PROMPT = """你是一名严谨的学习笔记整理助手。用户会给你一张图片（可能是课堂板书、PPT、纸质笔记或屏幕截图），
请你只根据图片中清晰可见的内容，整理成 Markdown 笔记和复习卡片。

要求：
1. 不要编造图片里没有的内容；看不清的地方请写"（图片不清晰）"。
2. note_md 用简体中文书写，结构清晰：可用二级/三级标题、要点列表、表格、LaTeX 公式（如 $E=mc^2$）。
3. cards 是用于复习的问答卡片，数量控制在 2~8 张；优先覆盖定义、公式、对比、易错点；每张卡的 evidence 写明依据来自图片中的哪句话或哪部分。
4. 如果图片里几乎没有可学习的内容，cards 返回空数组 []。
5. 只输出一个 JSON 对象，不要输出任何解释文字，不要用代码块包裹。JSON 结构如下：
{
  "title": "笔记标题，10 字以内为宜",
  "summary": "用一句话概括图片内容，50 字以内",
  "note_md": "Markdown 正文，换行用 \\n 表示",
  "cards": [
    {"question": "问题", "answer": "答案", "tags": ["标签1"], "evidence": "图片中的原文依据"}
  ]
}"""

# 用户提示词（随图片一起发给模型）
USER_PROMPT = "请整理这张图片的内容，并按约定的 JSON 结构输出。"


def validate_image(filename: str, data: bytes) -> str:
    """检查图片是否合法，合法则返回 MIME 类型，不合法抛出 ExtractError。"""
    suffix = Path(filename or "").suffix.lower()  # 取扩展名并转成小写，.JPG → .jpg
    mime = ALLOWED_IMAGE_TYPES.get(suffix)
    if not mime:
        raise ExtractError("只支持 jpg / jpeg / png / webp 四种图片格式，请换一张图片再试。")
    if not data:
        raise ExtractError("图片内容为空，请重新选择图片。")
    if len(data) > MAX_IMAGE_BYTES:
        limit_mb = MAX_IMAGE_BYTES // (1024 * 1024)
        raise ExtractError(f"图片超过 {limit_mb}MB 上限，请压缩或裁剪后再上传。")
    return mime


def build_messages(image_bytes: bytes, mime: str) -> list[dict[str, Any]]:
    """把图片（转成 base64）和两段提示词拼成接口要求的 messages 格式。"""
    # base64.b64encode 的结果是 bytes，需要 decode 成字符串才能放进 JSON
    b64 = base64.b64encode(image_bytes).decode("ascii")
    data_url = f"data:{mime};base64,{b64}"  # 这就是"内联图片"的标准写法
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            # 注意顺序：先放图片，再放文字指令，视觉模型识别效果通常更稳
            "content": [
                {"type": "image_url", "image_url": {"url": data_url}},
                {"type": "text", "text": USER_PROMPT},
            ],
        },
    ]


def _strip_code_fence(text: str) -> str:
    """模型有时会把 JSON 包在 ```json ... ``` 代码块里，这里帮它脱掉。"""
    t = text.strip()
    if t.startswith("```"):
        # 去掉第一行（``` 或 ```json）
        t = t.split("\n", 1)[1] if "\n" in t else ""
        # 去掉末尾的 ```
        if t.rstrip().endswith("```"):
            t = t.rstrip()[:-3]
    return t.strip()


def _normalize(data: dict[str, Any]) -> dict[str, Any]:
    """把模型返回的字典整理成项目内部统一使用的结构，并丢掉不合格的卡片。"""
    title = str(data.get("title") or "").strip() or "未命名笔记"
    summary = str(data.get("summary") or "").strip()
    note_md = data.get("note_md") or ""
    if not isinstance(note_md, str):
        note_md = str(note_md)  # 万一模型返回的不是字符串，强转一下避免报错
    note_md = note_md.strip()

    cards: list[dict[str, Any]] = []
    raw_cards = data.get("cards")
    if isinstance(raw_cards, list):
        for raw in raw_cards:
            if not isinstance(raw, dict):
                continue  # 不是字典的条目直接跳过
            question = str(raw.get("question") or "").strip()
            answer = str(raw.get("answer") or "").strip()
            if not question or not answer:
                continue  # 问题或答案为空，这张卡没用，跳过

            # tags 允许模型写成列表，也允许写成"数学，优化"这样的字符串
            raw_tags = raw.get("tags")
            tags: list[str] = []
            if isinstance(raw_tags, str):
                tags = [t.strip() for t in re.split(r"[,，、;；]", raw_tags) if t.strip()]
            elif isinstance(raw_tags, list):
                tags = [str(t).strip() for t in raw_tags if str(t).strip()]

            cards.append(
                {
                    "question": question,
                    "answer": answer,
                    "tags": tags,
                    "evidence": str(raw.get("evidence") or "").strip(),
                }
            )

    if not note_md and not cards:
        raise ExtractError("模型返回里既没有笔记也没有卡片，请换一张更清晰的图片重试。")

    return {"title": title, "summary": summary, "note_md": note_md, "cards": cards}


def parse_model_output(text: str) -> dict[str, Any]:
    """把模型返回的一段文本解析成 {title, summary, note_md, cards}。

    模型偶尔不听话：加代码块、前后带寒暄、JSON 不完整……这里做三层容错：
        1) 原样解析
        2) 去掉 ``` 代码块后再解析
        3) 截取第一个 "{" 到最后一个 "}" 之间的内容再解析
    全部失败就抛出 ExtractError。这个函数不联网，方便离线测试。
    """
    raw = (text or "").strip()
    if not raw:
        raise ExtractError("模型返回了空内容，请重试。")

    candidates = [_strip_code_fence(raw), raw]
    start, end = raw.find("{"), raw.rfind("}")
    if start != -1 and end > start:
        candidates.append(raw[start : end + 1])

    data: Any = None
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue  # 这个候选不行，换下一个
        if isinstance(parsed, dict):
            data = parsed
            break

    if data is None:
        raise ExtractError("模型返回的不是合法 JSON，已重试仍失败，请重新上传试试。")
    return _normalize(data)


def _backoff(attempt: int, total_attempts: int) -> None:
    """重试前等一会儿（1.5 秒、3 秒……），避免立刻猛敲接口。最后一次不等待。"""
    if attempt < total_attempts:
        time.sleep(1.5 * attempt)


def extract_from_image(image_bytes: bytes, filename: str, cfg: AppConfig) -> dict[str, Any]:
    """主入口：校验图片 → 调用通义视觉模型 → 解析 JSON。失败抛出带中文原因的 ExtractError。"""
    mime = validate_image(filename, image_bytes)  # 图片不合法会在这里直接报错

    if not cfg.api_key:
        raise ExtractError(
            "还没有配置 DASHSCOPE_API_KEY：请把 .env.example 复制成 .env，填入你的通义 API Key 后再试。"
        )

    # 通义 DashScope 的 OpenAI 兼容接口：在 base_url 后面拼 /chat/completions
    url = cfg.base_url.rstrip("/") + "/chat/completions"
    headers = {
        "Authorization": f"Bearer {cfg.api_key}",  # Bearer 后面跟 API Key
        "Content-Type": "application/json",
    }
    payload = {
        "model": cfg.model,
        "messages": build_messages(image_bytes, mime),
        "temperature": 0.2,  # 温度越低输出越稳定，笔记整理不需要发挥创造力
    }

    total_attempts = cfg.max_retries + 1  # 总尝试次数 = 首次 + 重试次数
    last_reason = ""  # 记录最后一次失败原因，全部失败时告诉用户

    for attempt in range(1, total_attempts + 1):
        # ---------- 第 1 步：发 HTTP 请求 ----------
        try:
            # with 语句会在代码块结束时自动关闭网络连接
            with httpx.Client(timeout=cfg.timeout) as client:
                resp = client.post(url, headers=headers, json=payload)
        except httpx.HTTPError as exc:
            # 网络超时、断网、DNS 失败等都会走到这里，值得重试
            last_reason = f"网络请求失败（{exc.__class__.__name__}）"
            _backoff(attempt, total_attempts)
            continue

        # 状态码不是 200 说明接口报错了，按类型分别处理
        if resp.status_code != 200:
            detail = resp.text[:300]  # 只取前 300 个字符，避免页面被超长报错刷屏
            if resp.status_code in (401, 403):
                # Key 不对或没权限：重试也没用，直接告诉用户怎么修
                raise ExtractError(
                    f"鉴权失败（HTTP {resp.status_code}）：请检查 .env 里的 DASHSCOPE_API_KEY 是否正确，"
                    f"账号是否已开通「{cfg.model}」模型（可在 config.toml 里换个模型名）。接口返回：{detail}"
                )
            if resp.status_code == 429 or resp.status_code >= 500:
                # 429=限流，5xx=服务端临时故障，等一会儿再试
                last_reason = f"HTTP {resp.status_code}（限流或服务繁忙）"
                _backoff(attempt, total_attempts)
                continue
            # 其它 4xx（例如 400 参数/模型名写错）重试无意义，直接报错
            raise ExtractError(f"调用模型失败（HTTP {resp.status_code}）：{detail}")

        # 从返回 JSON 里取出模型说的话：choices[0].message.content
        try:
            content = resp.json()["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            last_reason = "模型返回的数据结构不符合预期"
            _backoff(attempt, total_attempts)
            continue

        if not isinstance(content, str):
            last_reason = "模型返回的内容不是文本"
            _backoff(attempt, total_attempts)
            continue

        # ---------- 第 2 步：解析模型输出 ----------
        try:
            return parse_model_output(content)
        except ExtractError as exc:
            # 模型偶尔会输出格式不对的 JSON，这种情况也重试一次
            last_reason = str(exc)
            _backoff(attempt, total_attempts)
            continue

    raise ExtractError(f"调用模型失败（已尝试 {total_attempts} 次）：{last_reason}")
