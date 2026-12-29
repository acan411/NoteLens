"""读取 NoteLens 的配置（config.toml）和密钥（.env）。

为什么要单独一个文件？
    配置和业务逻辑分开，以后改模型名、改超时时间，只动 config.toml 就行，不用改代码。
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

# 项目根目录：本文件位于 src/notelens/config.py
# __file__ 是当前文件的路径，.resolve() 转成绝对路径，.parents 是"上级目录列表"：
#   parents[0] = src/notelens ，parents[1] = src ，parents[2] = NoteLens
# 这样无论你在哪个目录运行命令，都能准确定位到项目根目录。
PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass
class AppConfig:
    """程序运行需要的全部配置项。dataclass 会自动帮我们生成 __init__ 等方法。"""

    base_url: str      # 通义兼容接口地址
    model: str         # 视觉模型名
    api_key: str       # 通义 DashScope Key（可能为空，为空时调用模型会给出友好提示）
    timeout: float     # 单次请求超时（秒）
    max_retries: int   # 失败后额外重试次数
    output_dir: Path   # 结果输出目录（绝对路径）


def _parse_env_file(path: Path) -> dict[str, str]:
    """极简版 .env 解析器：一行一个 KEY=VALUE，忽略空行和 # 开头的注释。

    为什么不用第三方库？为了少一个依赖，也方便你看懂 .env 到底是怎么被读出来的。
    """
    values: dict[str, str] = {}
    if not path.exists():
        return values  # 没有 .env 文件不算错，后面会去看系统环境变量

    # encoding="utf-8" 很重要：Windows 默认可能是 GBK，中文注释会读乱
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()  # 去掉首尾空格
        if not line or line.startswith("#") or "=" not in line:
            continue  # 空行、注释行、格式不对的行都跳过
        key, _, value = line.partition("=")  # 只按第一个等号切分，Key 本身不会包含等号
        value = value.strip()
        # 去掉用户可能顺手加上的成对引号，例如 KEY="abc" → abc
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def load_config() -> AppConfig:
    """读取 config.toml 和 .env，组装成 AppConfig 对象。

    Key 的优先级（从高到低）：
        1. .env 文件里的 DASHSCOPE_API_KEY（推荐方式）
        2. 系统环境变量 DASHSCOPE_API_KEY
        3. config.toml 里的 api.api_key（不推荐，容易不小心提交）
    """
    toml_path = PROJECT_ROOT / "config.toml"
    if not toml_path.exists():
        raise FileNotFoundError(f"找不到配置文件：{toml_path}")

    # tomllib 是 Python 3.11+ 自带的 TOML 解析库，读取时必须用二进制模式 "rb"
    with toml_path.open("rb") as f:
        data = tomllib.load(f)

    api = data.get("api", {})        # 对应 config.toml 的 [api] 段
    output = data.get("output", {})  # 对应 [output] 段

    env_values = _parse_env_file(PROJECT_ROOT / ".env")
    key_env_name = str(api.get("api_key_env", "DASHSCOPE_API_KEY"))
    api_key = (
        env_values.get(key_env_name)          # 先找 .env
        or os.environ.get(key_env_name)       # 再找系统环境变量
        or api.get("api_key", "")             # 最后兜底 config.toml
    )

    # 输出目录：相对路径就拼到项目根目录下，绝对路径原样使用
    output_dir = Path(str(output.get("dir", "outputs")))
    if not output_dir.is_absolute():
        output_dir = PROJECT_ROOT / output_dir

    return AppConfig(
        base_url=str(api.get("base_url", "https://dashscope.aliyuncs.com/compatible-mode/v1")),
        model=str(api.get("model", "qwen3-vl-plus")),
        api_key=str(api_key).strip(),
        timeout=float(api.get("timeout", 90.0)),
        max_retries=int(api.get("max_retries", 1)),
        output_dir=output_dir,
    )
