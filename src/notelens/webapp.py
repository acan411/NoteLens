"""NoteLens 的网页部分：一个上传页面 + 一个处理接口。

整体结构（两层，比 RagGauge 更简单）：
    1) 前端 web/static/index.html：单页 HTML + 原生 JS，负责选图、预览、展示结果、下载文件。
    2) 本文件：FastAPI 后端，只做两件事——把页面发出去、接收图片并调用 extract / store。

接口清单：
    GET  /             返回上传页面 index.html
    POST /api/process  接收表单字段 image（一张图片）→ 生成笔记和卡片 → 返回 JSON

为什么不用后台任务？
    单张图片一次请求就能处理完（通常十几秒），直接同步返回最简单；
    RagGauge 用后台任务是因为批量评测要跑很久，这里用不上。
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from notelens import __version__
from notelens.config import load_config
from notelens.extract import ExtractError, extract_from_image
from notelens.store import save_result

# 前端静态文件所在目录：本文件同级的 web/static/
STATIC_DIR = Path(__file__).resolve().parent / "web" / "static"

# FastAPI 应用对象：下面的 @app.get / @app.post 就是把网址路径绑定到函数上
app = FastAPI(title="NoteLens", version=__version__)


@app.get("/")
def index() -> FileResponse:
    """浏览器打开 http://127.0.0.1:7861/ 时，返回上传页面。"""
    return FileResponse(STATIC_DIR / "index.html")


@app.post("/api/process")
def process(image: UploadFile = File(...)) -> dict:
    """接收网页上传的一张图片 → 生成笔记和卡片 → 存盘 → 把结果返回给网页。

    参数 image 对应前端 FormData 里的字段名 "image"，两者必须一致。
    """
    try:
        # 每次请求都重新读配置：你改完 config.toml / .env 后刷新页面重传即可生效，不用重启
        cfg = load_config()
        # image.file 是上传文件的二进制流，read() 一次全部读成 bytes
        image_bytes = image.file.read()
        filename = image.filename or "未命名图片"

        result = extract_from_image(image_bytes, filename, cfg)  # 调模型（核心）
        job_dir = save_result(result, filename, cfg.output_dir)  # 写 note.md 和 cards.jsonl
    except ExtractError as exc:
        # ExtractError 的 message 都是写给用户看的中文，网页会把它显示成红字提示。
        # 400 表示"这次请求没能处理成功"，前端统一按失败处理即可。
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        # 例如 config.toml 被误删，属于服务端环境问题
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    # 返回给前端的内容：
    #   title / summary / note_md / cards 用来在页面上展示
    #   note_file / cards_file 是刚写到磁盘的两个文件的完整文本，供"下载"按钮使用
    #   output_dir / note_path / cards_path 用来告诉用户文件存在哪里
    return {
        "ok": True,
        "title": result["title"],
        "summary": result["summary"],
        "note_md": result["note_md"],
        "cards": result["cards"],
        "note_file": (job_dir / "note.md").read_text(encoding="utf-8"),
        "cards_file": (job_dir / "cards.jsonl").read_text(encoding="utf-8"),
        "output_dir": str(job_dir),
        "note_path": str(job_dir / "note.md"),
        "cards_path": str(job_dir / "cards.jsonl"),
    }


@app.exception_handler(Exception)
def _unexpected_error(request, exc: Exception) -> JSONResponse:
    """兜底：万一出现没预料到的异常，也返回一句看得懂的中文，而不是一整页报错堆栈。"""
    return JSONResponse(
        status_code=500,
        content={"detail": f"服务内部出错了：{exc.__class__.__name__}: {exc}"},
    )


def main() -> None:
    """命令行入口：运行 `uv run notelens-web` 时执行的就是这个函数。"""
    import uvicorn  # 放在函数里导入，只有真正启动服务时才需要它

    print("NoteLens 已启动，请用浏览器打开： http://127.0.0.1:7861  （按 Ctrl+C 停止）")
    # 只监听本机 127.0.0.1，局域网里的其他设备访问不到，更安全。
    # 如果 7861 端口被占用，把下面这个数字改成别的（比如 7862）即可。
    uvicorn.run(app, host="127.0.0.1", port=7861)


if __name__ == "__main__":
    # 允许用 `uv run python -m notelens.webapp` 的方式直接启动
    main()
