# NoteLens 笔记镜 · 图片变笔记和卡片

把一张笔记 / 板书 / 截图上传到网页，调用通义视觉模型（默认 `qwen3-vl-plus`），自动生成：

- `note.md`：结构化 Markdown 笔记（标题、一句话概括、正文、复习卡片）
- `cards.jsonl`：复习卡片，每行一个 JSON（`question` / `answer` / `tags` / `evidence`）

> 不熟悉 Python？没关系，按下面步骤**复制粘贴命令**即可，不需要看懂代码也能跑起来。

## 快速开始（三步）

```bash
# 第 1 步：进入项目目录
#   最省事：在 Trae 里「打开文件夹」选中 D:\WorkSpace\ai-learn\repo\NoteLens，再开终端，默认就在这个目录里
#   手动 cd 的话按你的终端选一行：
#     Git Bash   ：cd "/d/WorkSpace/ai-learn/repo/NoteLens"
#     PowerShell ：cd D:\WorkSpace\ai-learn\repo\NoteLens
#     cmd        ：cd /d D:\WorkSpace\ai-learn\repo\NoteLens

# 第 2 步：安装依赖（会自动使用 Python 3.12；已经装过就跳过）
uv sync --extra dev

# 第 3 步：启动网页服务
uv run notelens-web
```

然后在浏览器打开 <http://127.0.0.1:7861>。停止服务在终端里按 `Ctrl + C`。

> **必须先配好 Key**：把 `.env.example` 复制一份改名为 `.env`（在资源管理器里复制粘贴改名即可），
> 用记事本打开，在 `DASHSCOPE_API_KEY=` 后面填上你的通义 DashScope API Key，保存。
> 没配 Key 也能打开页面，但点「生成」会提示缺少 Key。

## 使用流程

1. 点击虚线框选择图片（或把图片拖进去），支持 jpg / png / webp，单张 ≤ 8MB；
2. 点击「生成笔记与卡片」，等待模型识别（页面会显示"识别中"）；
3. 右侧展示 Markdown 原文和卡片列表，可点按钮下载 `note.md` / `cards.jsonl`；
4. 同时会在 `outputs\<时间戳>_<随机串>\` 下自动保存这两个文件。

## 程序流程图（上传一张图发生了什么）

### 先看大概：4 步

```mermaid
flowchart LR
    A["1. 你上传图片"] --> B["2. 发给通义视觉模型识别"]
    B --> C["3. 整理成笔记和复习卡片"]
    C --> D["4. 页面展示，并保存成两个文件"]
```

### 再看细节：时序图（谁调谁）

```mermaid
sequenceDiagram
    autonumber
    actor U as 用户浏览器
    participant W as webapp.py（FastAPI）
    participant E as extract.py
    participant D as 通义视觉模型
    participant S as store.py
    U->>W: GET / → 返回 index.html 上传页面
    U->>W: POST /api/process 上传图片
    W->>W: load_config 每次重读 config.toml + .env
    W->>E: extract_from_image(图片字节, 文件名, cfg)
    E->>E: validate_image 校验格式与 ≤8MB；图片转 base64
    loop 最多 1 + max_retries 次
        E->>D: POST /chat/completions（system + 图片 + 文字指令）
        D-->>E: 返回文本（期望是 JSON）
        E->>E: parse_model_output 三层容错解析并校验字段
        Note over E: 网络错误 / 429 / 5xx / JSON 不合法 → 退避后重试
    end
    E-->>W: 返回 {title, summary, note_md, cards}
    W->>S: save_result 新建 outputs/时间戳_随机串/
    S-->>W: 写入 note.md + cards.jsonl，返回目录
    W-->>U: 返回 JSON（展示内容 + 两个文件全文 + 保存路径）
```

## 目录结构

```
NoteLens/
├── config.toml              配置文件：模型名、超时、重试次数、输出目录
├── .env.example             Key 模板；复制为 .env 后填写
├── pyproject.toml           依赖清单与入口命令（notelens-web）
├── samples/                 3 张合成样例图，可直接拿来试用
├── tests/test_extract.py    离线测试（不联网、不花 token）
└── src/notelens/
    ├── __init__.py          包说明
    ├── config.py            读 config.toml 和 .env
    ├── extract.py           校验图片 → 调通义视觉模型 → 解析 JSON（核心）
    ├── store.py             写 note.md 和 cards.jsonl
    ├── webapp.py            FastAPI 后端：GET / 和 POST /api/process
    └── web/static/index.html 单页上传界面（原生 HTML+JS，无外部依赖）
```

## 配置说明（config.toml）

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `api.base_url` | DashScope 兼容模式地址 | 一般不用改 |
| `api.model` | `qwen3-vl-plus` | 视觉模型；提示 403/模型不存在时改成 `qwen-vl-plus` |
| `api.timeout` | `90.0` | 单次请求超时（秒） |
| `api.max_retries` | `1` | 失败后额外重试次数（网络错、429、5xx、JSON 解析失败都会重试） |
| `output.dir` | `outputs` | 结果保存目录（相对项目根目录） |

改完保存即可，**下一次上传自动生效，不用重启服务**。

## 生成文件长什么样

`cards.jsonl` 每行一个对象：

```json
{"question": "什么是过拟合？", "answer": "训练集表现好、测试集明显变差。", "tags": ["机器学习"], "evidence": "训练集表现很好，测试集表现明显变差"}
```

## 跑测试（离线，不消耗 token）

```bash
uv run pytest
```

测试覆盖：模型输出解析（纯 JSON / 代码块 / 前后带文字 / 脏数据过滤）、图片校验、保存文件、`.env` 解析。

## 常见问题

| 现象 | 原因与处理 |
| --- | --- |
| 提示「鉴权失败（HTTP 401/403）」 | Key 填错或没开通该模型；检查 `.env`，或把 `config.toml` 的 `model` 改成 `qwen-vl-plus` |
| 提示「还没有配置 DASHSCOPE_API_KEY」 | `.env` 没建或没填；按上面第 2 步操作 |
| 提示「HTTP 429（限流或服务繁忙）」 | 调用太频繁，等一会儿再试 |
| 提示「模型返回的不是合法 JSON」 | 模型这次没按格式输出，已自动重试仍失败就重新上传一次，或换更清晰的图片 |
| 提示「图片超过 8MB 上限」 | 截图/压缩后再传 |
| 启动时端口被占用 | 打开 `src/notelens/webapp.py`，把 `7861` 改成 `7862` 等其它端口 |
| 想换模型 / 换笔记风格 | 模型改 `config.toml`；提示词在 `src/notelens/extract.py` 顶部的 `SYSTEM_PROMPT` |

## 隐私提醒

图片会以 base64 形式发送到通义云端接口进行处理，**请勿上传含身份证、密码、他人隐私等敏感内容的图片**。
生成结果保存在本地 `outputs/` 目录，已在 `.gitignore` 中忽略，不会进入 git。

## 本版范围（不做的事）

只做「图片 → 笔记/卡片」一条线：不支持语音、不支持本地模型、不导出 Anki、没有数据库和用户系统。
