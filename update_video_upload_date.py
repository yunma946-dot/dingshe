"""让顶奢的 Excel 导入脚本读取带时区的视频上传日期。"""

from __future__ import annotations

import argparse
import ast
from io import BytesIO
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile
from tokenize import detect_encoding


VIDEO_DATE_FIELD = "视频上传日期"
FORMATTER = "video_upload_date_text"
FORMATTER_SOURCE = """def video_upload_date_text(value: object) -> str:
    from datetime import datetime, timedelta, timezone

    text = cell_text(value)
    if not text:
        return ""
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        timestamp = value if isinstance(value, datetime) else datetime.fromisoformat(text)
    except ValueError:
        timestamp = datetime.fromisoformat(date_text(value))
    if timestamp.utcoffset() is None:
        timestamp = timestamp.replace(tzinfo=timezone(timedelta(hours=8)))
    return timestamp.isoformat(timespec="seconds")
"""


def patch_importer(source: str, filename: str) -> str:
    tree = ast.parse(source, filename)
    formatters = {
        fn.name: fn for fn in tree.body if isinstance(fn, ast.FunctionDef)
    }
    video_date_calls = [
        call.func
        for call in ast.walk(tree)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Name)
        and call.func.id in {"date_text", FORMATTER}
        and any(
            isinstance(node, ast.Constant) and node.value == VIDEO_DATE_FIELD
            for arg in call.args
            for node in ast.walk(arg)
        )
    ]
    if len(video_date_calls) != 1 or "date_text" not in formatters or "cell_text" not in formatters:
        raise ValueError("未找到适用的视频日期导入逻辑。请核对项目中的 import_profiles_excel.py。")
    call = video_date_calls[0]
    if call.id == FORMATTER and FORMATTER in formatters:
        return source
    if FORMATTER in formatters or call.id != "date_text":
        raise ValueError("发现已有的视频日期格式化函数，请核对当前导入脚本。")

    lines = source.splitlines(keepends=True)
    line = lines[call.lineno - 1].encode("utf-8")
    start = call.col_offset
    end = start + len(call.id)
    lines[call.lineno - 1] = (
        line[:start] + FORMATTER.encode("ascii") + line[end:]
    ).decode("utf-8")
    newline = "\r\n" if "\r\n" in source else "\n"
    index = formatters["date_text"].end_lineno
    lines[index:index] = [newline, newline, FORMATTER_SOURCE.replace("\n", newline)]
    updated = "".join(lines)
    compile(updated, filename, "exec")
    return updated


def update_importer(path: Path) -> Path | None:
    original = path.read_bytes()
    encoding, _ = detect_encoding(BytesIO(original).readline)
    source = original.decode(encoding)
    updated = patch_importer(source, str(path))
    if updated == source:
        return None

    with NamedTemporaryFile(
        dir=path.parent, prefix="import_profiles_excel.before-video-date.",
        suffix=".bak", delete=False,
    ) as backup:
        backup.write(original)

    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as target:
            temporary = Path(target.name)
            target.write(updated.encode(encoding))
        shutil.copymode(path, temporary)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return Path(backup.name)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "project", type=Path, nargs="?", default=Path(__file__).resolve().parent,
        help="顶奢项目目录，默认使用本脚本所在的目录",
    )
    args = parser.parse_args()
    importer = args.project / "import_profiles_excel.py"
    try:
        backup = update_importer(importer)
    except (OSError, SyntaxError, ValueError) as exc:
        parser.exit(1, f"更新失败。{exc}\n")
    if backup is None:
        print("视频日期导入已支持时区。")
    else:
        print("视频日期导入已更新，可以运行「一键更新网站」。")
        print(f"原文件备份在 {backup}")


if __name__ == "__main__":
    main()
