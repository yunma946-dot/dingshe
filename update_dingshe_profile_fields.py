"""让顶奢更新网站时优先读取工作表里的资料页文案。"""

from __future__ import annotations

import argparse
import ast
from io import BytesIO
from pathlib import Path
from shutil import copymode
from tempfile import NamedTemporaryFile
from tokenize import detect_encoding


PROFILE_COLUMNS = {
    "seo_description": "SEO描述",
    "body_1": "正文1",
    "image_1_alt": "图片1 ALT",
    "image_1_caption": "图片1说明",
    "image_2_alt": "图片2 ALT",
    "image_2_caption": "图片2说明",
    "image_3_alt": "图片3 ALT",
    "image_3_caption": "图片3说明",
    "video_title": "视频标题",
    "video_description": "视频描述",
}

LEGACY_WORKBOOK_REWRITE = ast.parse(
    'formula_workbook = load_workbook(workbook_path, data_only=False)\n'
    'require_sheets(formula_workbook)\n'
    'if sync_profile_auto_formulas(formula_workbook):\n'
    '    formula_workbook.save(workbook_path)\n'
).body


def literal_key(node: ast.expr | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def field_first(expression: ast.expr, column: str) -> bool:
    if isinstance(expression, ast.BoolOp) and isinstance(expression.op, ast.Or):
        expression = expression.values[0]
    return (
        isinstance(expression, ast.Call)
        and isinstance(expression.func, ast.Name)
        and expression.func.id == "value"
        and len(expression.args) == 2
        and isinstance(expression.args[0], ast.Name)
        and expression.args[0].id == "row"
        and literal_key(expression.args[1]) == column
    )


def patch_importer(source: str, filename: str) -> str:
    tree = ast.parse(source, filename)
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    try:
        read_profiles = functions["read_profiles"]
        read_workbook = functions["read_workbook"]
    except KeyError as exc:
        raise ValueError("找不到顶奢的资料导入函数。请使用项目里的 import_profiles_excel.py。") from exc

    descendants = list(ast.walk(read_profiles))
    records = [
        node for node in descendants
        if isinstance(node, ast.Dict) and PROFILE_COLUMNS.keys() <= {literal_key(key) for key in node.keys}
    ]
    if len(records) != 1 or not any(
        isinstance(node, ast.FunctionDef) and node.name == "value" for node in read_profiles.body
    ):
        raise ValueError("资料字段的导入格式未识别。请核对项目里的 import_profiles_excel.py。")
    record = records[0]
    expressions = {literal_key(key): value for key, value in zip(record.keys, record.values)}

    encoded = source.encode("utf-8")
    line_start = [0]
    for line in source.splitlines(keepends=True):
        line_start.append(line_start[-1] + len(line.encode("utf-8")))

    edits = []
    for key, column in PROFILE_COLUMNS.items():
        expression = expressions[key]
        if key == "seo_description" and isinstance(expression, ast.Name):
            variable = expression.id
            definitions = [
                node.value for node in descendants
                if isinstance(node, ast.Assign)
                and any(isinstance(target, ast.Name) and target.id == variable for target in node.targets)
            ]
            if len(definitions) == 1:
                expression = definitions[0]
        if field_first(expression, column):
            continue
        start = line_start[expression.lineno - 1] + expression.col_offset
        end = line_start[expression.end_lineno - 1] + expression.end_col_offset
        prefix = f"value(row, {column!r}) or (".encode("utf-8")
        edits.append((start, end, prefix + encoded[start:end] + b")"))

    workbook_body = read_workbook.body
    rewrite_signature = [ast.dump(node) for node in LEGACY_WORKBOOK_REWRITE]
    body_signature = [ast.dump(node) for node in workbook_body]
    rewrite = [
        workbook_body[i : i + len(rewrite_signature)]
        for i in range(len(workbook_body))
        if body_signature[i : i + len(rewrite_signature)] == rewrite_signature
    ]
    has_auto_rewrite = any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "sync_profile_auto_formulas"
        for node in ast.walk(read_workbook)
    )
    if has_auto_rewrite:
        if len(rewrite) != 1:
            raise ValueError("当前版本的自动公式写回方式不同。请核对项目里的 import_profiles_excel.py。")
        first, _, last = rewrite[0]
        edits.append((line_start[first.lineno - 1], line_start[last.end_lineno], b""))

    for start, end, replacement in sorted(edits, reverse=True):
        encoded = encoded[:start] + replacement + encoded[end:]
    updated = encoded.decode("utf-8")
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
        dir=path.parent, prefix="import_profiles_excel.before-profile-fields.", suffix=".bak", delete=False
    ) as backup:
        backup.write(original)

    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as target:
            temporary = Path(target.name)
            target.write(updated.encode(encoding))
        copymode(path, temporary)
        if path.read_bytes() != original:
            raise ValueError("导入脚本在更新期间发生了变化，请重新运行。")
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
        print("资料导入脚本已支持工作表文案，可以运行「一键更新网站」。")
    else:
        print("资料导入已更新，可以运行「一键更新网站」。")
        print(f"原文件备份在 {backup}")


if __name__ == "__main__":
    main()
