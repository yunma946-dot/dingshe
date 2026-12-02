import io
import json
import posixpath
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile


PACKAGE = Path(__file__).resolve().parent
WORKBOOK_NAME = "顶奢_整站资料批量编辑.xlsx"
FOOTER = {
    "description": "顶奢模特资料库展示上海、广州、深圳、北京和杭州的外围模特资料。可查看对应的照片、视频及个人介绍。",
    "address": "123 Fashion Avenue, Suite 400, New York, NY 10001, USA",
}
SPREADSHEET_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
DOCUMENT_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


def is_project(path):
    return (path / "tools/build_site.py").is_file() and (path / WORKBOOK_NAME).is_file()


def find_project():
    if len(sys.argv) > 1:
        return Path(sys.argv[1]).resolve()
    for path in (PACKAGE, PACKAGE.parent, PACKAGE.parent / "dingshe-site"):
        if is_project(path):
            return path
    supplied = input("请把顶奢项目文件夹拖到这里，按回车：").strip().strip('"')
    return Path(supplied).resolve()


def update_workbook(data):
    ns = {"x": SPREADSHEET_NS}
    with ZipFile(io.BytesIO(data)) as source:
        workbook = ET.fromstring(source.read("xl/workbook.xml"))
        sheet = workbook.find("./x:sheets/x:sheet[@name='页脚设置']", ns)
        if sheet is None:
            raise ValueError("工作表缺少「页脚设置」。")
        relation_id = sheet.attrib[f"{{{DOCUMENT_REL_NS}}}id"]
        relations = ET.fromstring(source.read("xl/_rels/workbook.xml.rels"))
        relation = relations.find(f"{{{PACKAGE_REL_NS}}}Relationship[@Id='{relation_id}']")
        if relation is None:
            raise ValueError("无法定位「页脚设置」工作表。")
        target = relation.attrib["Target"]
        member = target.lstrip("/") if target.startswith("/") else posixpath.normpath("xl/" + target)
        footer_sheet = ET.fromstring(source.read(member))
        shared_strings = []
        if "xl/sharedStrings.xml" in source.namelist():
            entries = ET.fromstring(source.read("xl/sharedStrings.xml"))
            for entry in entries.findall("x:si", ns):
                shared_strings.append("".join(t.text or "" for t in entry.findall(".//x:t", ns)))

        def cell_text(cell):
            value = cell.findtext("x:v", default="", namespaces=ns)
            if cell.get("t") == "s":
                return shared_strings[int(value)]
            if cell.get("t") == "inlineStr":
                return "".join(node.text or "" for node in cell.findall("x:is//x:t", ns))
            return value

        found = set()
        changed = False
        for row in footer_sheet.findall("x:sheetData/x:row", ns):
            key = row.find(f"x:c[@r='B{row.attrib['r']}']", ns)
            if key is None or (field := cell_text(key)) not in FOOTER:
                continue
            value = row.find(f"x:c[@r='D{row.attrib['r']}']", ns)
            if value is None or field in found:
                raise ValueError(f"无法唯一确定「页脚设置」里的 {field} 内容单元格。")
            found.add(field)
            if cell_text(value) == FOOTER[field]:
                continue
            for child in list(value):
                value.remove(child)
            value.set("t", "inlineStr")
            inline = ET.SubElement(value, f"{{{SPREADSHEET_NS}}}is")
            ET.SubElement(inline, f"{{{SPREADSHEET_NS}}}t").text = FOOTER[field]
            changed = True
        if found != FOOTER.keys():
            raise ValueError("找不到「页脚设置」中的说明和地址。")
        if not changed:
            return data
        ET.register_namespace("", SPREADSHEET_NS)
        ET.register_namespace("r", DOCUMENT_REL_NS)
        updated = io.BytesIO()
        with ZipFile(updated, "w") as destination:
            for entry in source.infolist():
                payload = ET.tostring(footer_sheet, encoding="utf-8") if entry.filename == member else source.read(entry)
                destination.writestr(entry, payload)
        return updated.getvalue()


def main():
    root = find_project()
    if not is_project(root) or not (root / ".git").exists():
        raise ValueError("请选择顶奢项目根目录，这一层应包含 tools、dist 和整站工作表。")
    patch = ["git", "apply", "--ignore-space-change"]
    patch_file = str(PACKAGE / "site.patch")
    already_applied = subprocess.run(
        [*patch, "--reverse", "--check", patch_file], cwd=root, capture_output=True,
    ).returncode == 0
    if not already_applied:
        subprocess.run([*patch, "--check", patch_file], cwd=root, check=True)

    workbook_path = root / WORKBOOK_NAME
    site_path = root / "site_content.json"
    old_workbook = workbook_path.read_bytes()
    revised_workbook = update_workbook(old_workbook)
    config = json.loads(site_path.read_text(encoding="utf-8"))
    config["footer"].update(FOOTER)
    revised_config = (json.dumps(config, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    if revised_workbook != old_workbook or revised_config != site_path.read_bytes():
        storage = PACKAGE if not PACKAGE.is_relative_to(root) else root.parent
        backup = storage / ("顶奢设置备份-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
        backup.mkdir()
        shutil.copy2(workbook_path, backup / workbook_path.name)
        shutil.copy2(site_path, backup / site_path.name)
        print(f"原设置已备份至 {backup}", flush=True)
        for path, content in ((workbook_path, revised_workbook), (site_path, revised_config)):
            if content != path.read_bytes():
                temporary = path.with_suffix(path.suffix + ".dingshe.tmp")
                try:
                    temporary.write_bytes(content)
                    temporary.replace(path)
                finally:
                    temporary.unlink(missing_ok=True)

    if not already_applied:
        subprocess.run([*patch, patch_file], cwd=root, check=True)
    for script in ("build_site.py", "check_site.py"):
        subprocess.run([sys.executable, str(root / "tools" / script)], cwd=root, check=True)
    print("更新完成。可用原有的「上传到GitHub.bat」发布。")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"更新未完成：{error}", file=sys.stderr)
        sys.exit(1)
