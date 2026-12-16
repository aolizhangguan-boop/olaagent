# -*- coding: utf-8 -*-
"""文档工具：零依赖读写 docx / xlsx / txt / md / csv。

docx、xlsx 本质是 zip + XML，这里只用标准库 zipfile + ElementTree：
- read_docx(path) -> str：按段落提取文本（表格内段落也在内）。
- write_docx(path, text)：按换行分段，行首 # / ## / ### 是
  一/二/三级标题（内置 Heading 样式），生成 Word/WPS 能打开的 docx。
- read_xlsx(path) -> {工作表名: [[单元格, ...], ...]}：
  支持 sharedStrings、inlineStr、数值、布尔、公式缓存值；
  按列字母定位，缺失单元格补 ""，缺失行补 []。
- write_xlsx(path, rows)：rows 是 list[list]（单表 Sheet1）或
  {工作表名: list[list]}（多表）；字符串写 inlineStr，数字写数值，
  bool 写布尔，None 留空。
工具层 tool_read_document / tool_write_document(args, cfg) 返回中文
字符串，路径经 tools.files.resolve_path 按文件权限把关。
"""
import csv
import io
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"

ET.register_namespace("w", _W)
ET.register_namespace("r", _R)

_TEXT_SUFFIXES = (".txt", ".md", ".csv", ".tsv", ".log")
_MAX_READ_CHARS = 200000


def _xml_bytes(root):
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _open_zip(path, kind):
    try:
        return zipfile.ZipFile(str(path))
    except Exception:
        raise ValueError("打不开这个 %s 文件：%s（可能已损坏，或根本不是 %s）"
                         % (kind, path, kind))


def _zip_read(zf, name, kind):
    try:
        return zf.read(name)
    except KeyError:
        raise ValueError("这个 %s 文件不完整：缺少 %s" % (kind, name))


# ---------- docx ----------
def read_docx(path):
    """提取 docx 全部段落文本，段落之间用换行连接。"""
    with _open_zip(path, "docx") as zf:
        raw = _zip_read(zf, "word/document.xml", "docx")
    try:
        root = ET.fromstring(raw)
    except Exception:
        raise ValueError("这个 docx 文件的正文 XML 损坏了，读不出来：%s" % path)
    paragraphs = []
    for para in root.iter("{%s}p" % _W):
        parts = []
        for node in para.iter():
            if node.tag == "{%s}t" % _W:
                parts.append(node.text or "")
            elif node.tag == "{%s}tab" % _W:
                parts.append("\t")
            elif node.tag in ("{%s}br" % _W, "{%s}cr" % _W):
                parts.append("\n")
        paragraphs.append("".join(parts))
    return "\n".join(paragraphs)


def _docx_styles_xml():
    styles = ET.Element("{%s}styles" % _W)
    normal = ET.SubElement(styles, "{%s}style" % _W,
                           {"{%s}type" % _W: "paragraph",
                            "{%s}default" % _W: "1",
                            "{%s}styleId" % _W: "Normal"})
    ET.SubElement(normal, "{%s}name" % _W, {"{%s}val" % _W: "Normal"})
    for level, size in ((1, 32), (2, 28), (3, 24)):
        style = ET.SubElement(styles, "{%s}style" % _W,
                              {"{%s}type" % _W: "paragraph",
                               "{%s}styleId" % _W: "Heading%d" % level})
        ET.SubElement(style, "{%s}name" % _W,
                      {"{%s}val" % _W: "heading %d" % level})
        ET.SubElement(style, "{%s}basedOn" % _W, {"{%s}val" % _W: "Normal"})
        ET.SubElement(style, "{%s}next" % _W, {"{%s}val" % _W: "Normal"})
        rpr = ET.SubElement(style, "{%s}rPr" % _W)
        ET.SubElement(rpr, "{%s}b" % _W)
        ET.SubElement(rpr, "{%s}sz" % _W, {"{%s}val" % _W: str(size)})
        ET.SubElement(rpr, "{%s}szCs" % _W, {"{%s}val" % _W: str(size)})
    return _xml_bytes(styles)


def write_docx(path, text):
    """把 text 写成 docx：换行分段，# / ## / ### 开头是标题。"""
    path = Path(path)
    document = ET.Element("{%s}document" % _W)
    body = ET.SubElement(document, "{%s}body" % _W)
    for line in str(text or "").split("\n"):
        heading = re.match(r"^(#{1,3})\s+(.*)$", line)
        para = ET.SubElement(body, "{%s}p" % _W)
        content = line
        if heading:
            content = heading.group(2)
            ppr = ET.SubElement(para, "{%s}pPr" % _W)
            ET.SubElement(ppr, "{%s}pStyle" % _W,
                          {"{%s}val" % _W: "Heading%d" % len(heading.group(1))})
        if content:
            run = ET.SubElement(para, "{%s}r" % _W)
            node = ET.SubElement(run, "{%s}t" % _W)
            node.set(_XML_SPACE, "preserve")
            node.text = content
    sect = ET.SubElement(body, "{%s}sectPr" % _W)
    ET.SubElement(sect, "{%s}pgSz" % _W,
                  {"{%s}w" % _W: "11906", "{%s}h" % _W: "16838"})
    ET.SubElement(sect, "{%s}pgMar" % _W,
                  {"{%s}top" % _W: "1440", "{%s}right" % _W: "1440",
                   "{%s}bottom" % _W: "1440", "{%s}left" % _W: "1440"})

    content_types = ET.Element("{%s}Types" % _CT)
    ET.SubElement(content_types, "{%s}Default" % _CT,
                  {"Extension": "rels",
                   "ContentType": "application/vnd.openxmlformats-"
                                  "package.relationships+xml"})
    ET.SubElement(content_types, "{%s}Default" % _CT,
                  {"Extension": "xml", "ContentType": "application/xml"})
    ET.SubElement(content_types, "{%s}Override" % _CT,
                  {"PartName": "/word/document.xml",
                   "ContentType": "application/vnd.openxmlformats-"
                                  "officedocument.wordprocessingml."
                                  "document.main+xml"})
    ET.SubElement(content_types, "{%s}Override" % _CT,
                  {"PartName": "/word/styles.xml",
                   "ContentType": "application/vnd.openxmlformats-"
                                  "officedocument.wordprocessingml.styles+xml"})
    rels = ET.Element("{%s}Relationships" % _REL)
    ET.SubElement(rels, "{%s}Relationship" % _REL,
                  {"Id": "rId1",
                   "Type": _R + "/officeDocument",
                   "Target": "word/document.xml"})
    doc_rels = ET.Element("{%s}Relationships" % _REL)
    ET.SubElement(doc_rels, "{%s}Relationship" % _REL,
                  {"Id": "rId1", "Type": _R + "/styles",
                   "Target": "styles.xml"})

    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(str(path), "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _xml_bytes(content_types))
        zf.writestr("_rels/.rels", _xml_bytes(rels))
        zf.writestr("word/document.xml", _xml_bytes(document))
        zf.writestr("word/styles.xml", _docx_styles_xml())
        zf.writestr("word/_rels/document.xml.rels", _xml_bytes(doc_rels))
    return path


# ---------- xlsx ----------
def _col_index(letters):
    index = 0
    for ch in letters:
        index = index * 26 + (ord(ch.upper()) - ord("A") + 1)
    return index - 1


def _col_letters(index):
    letters = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        letters = chr(ord("A") + rem) + letters
    return letters


def _shared_strings(zf):
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
    return ["".join(t.text or "" for t in si.iter("{%s}t" % _S))
            for si in root.findall("{%s}si" % _S)]


def _cell_value(cell, shared):
    cell_type = cell.get("t") or "n"
    if cell_type == "inlineStr":
        is_node = cell.find("{%s}is" % _S)
        if is_node is None:
            return ""
        return "".join(t.text or "" for t in is_node.iter("{%s}t" % _S))
    value_node = cell.find("{%s}v" % _S)
    if value_node is None or value_node.text is None:
        return ""
    raw = value_node.text
    if cell_type == "s":
        try:
            return shared[int(raw)]
        except (ValueError, IndexError):
            return ""
    if cell_type == "b":
        return raw in ("1", "true", "TRUE")
    if cell_type in ("str", "e"):
        return raw
    try:
        number = float(raw)
    except ValueError:
        return raw
    return int(number) if number == int(number) else number


def _read_sheet(zf, name, shared):
    root = ET.fromstring(_zip_read(zf, name, "xlsx"))
    sheet_data = root.find("{%s}sheetData" % _S)
    rows = []
    if sheet_data is None:
        return rows
    for row in sheet_data.findall("{%s}row" % _S):
        try:
            row_index = int(row.get("r")) - 1
        except (TypeError, ValueError):
            row_index = len(rows)
        while len(rows) <= row_index:
            rows.append([])
        cells = {}
        next_col = 0
        for cell in row.findall("{%s}c" % _S):
            ref = cell.get("r") or ""
            match = re.match(r"^([A-Za-z]+)", ref)
            col = _col_index(match.group(1)) if match else next_col
            cells[col] = _cell_value(cell, shared)
            next_col = col + 1
        if cells:
            rows[row_index] = [cells.get(i, "")
                               for i in range(max(cells) + 1)]
    width = max((len(row) for row in rows), default=0)
    return [row + [""] * (width - len(row)) if row else row
            for row in rows]


def read_xlsx(path):
    """读 xlsx，返回 {工作表名: [[单元格, ...], ...]}。"""
    with _open_zip(path, "xlsx") as zf:
        shared = _shared_strings(zf)
        workbook = ET.fromstring(_zip_read(zf, "xl/workbook.xml", "xlsx"))
        rels = {}
        if "xl/_rels/workbook.xml.rels" in zf.namelist():
            rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
            for rel in rels_root.findall("{%s}Relationship" % _REL):
                rels[rel.get("Id")] = rel.get("Target") or ""
        result = {}
        sheets = workbook.find("{%s}sheets" % _S)
        if sheets is None:
            return result
        for position, sheet in enumerate(sheets.findall("{%s}sheet" % _S)):
            name = sheet.get("name") or ("Sheet%d" % (position + 1))
            target = rels.get(sheet.get("{%s}id" % _R), "")
            if not target:
                target = "worksheets/sheet%d.xml" % (position + 1)
            if target.startswith("/"):
                part = target.lstrip("/")
            elif target.startswith("xl/"):
                part = target
            else:
                part = "xl/" + target
            result[name] = _read_sheet(zf, part, shared)
        return result


def _sheet_xml(rows):
    worksheet = ET.Element("{%s}worksheet" % _S)
    sheet_data = ET.SubElement(worksheet, "{%s}sheetData" % _S)
    for row_index, row in enumerate(rows or []):
        row_node = ET.SubElement(sheet_data, "{%s}row" % _S,
                                 {"r": str(row_index + 1)})
        if not isinstance(row, (list, tuple)):
            row = [row]
        for col_index, value in enumerate(row):
            if value is None:
                continue
            ref = "%s%d" % (_col_letters(col_index), row_index + 1)
            cell = ET.SubElement(row_node, "{%s}c" % _S, {"r": ref})
            if isinstance(value, bool):
                cell.set("t", "b")
                ET.SubElement(cell, "{%s}v" % _S).text = "1" if value else "0"
            elif isinstance(value, (int, float)):
                ET.SubElement(cell, "{%s}v" % _S).text = repr(value)
            else:
                cell.set("t", "inlineStr")
                is_node = ET.SubElement(cell, "{%s}is" % _S)
                node = ET.SubElement(is_node, "{%s}t" % _S)
                node.set(_XML_SPACE, "preserve")
                node.text = str(value)
    return _xml_bytes(worksheet)


def _clean_sheet_name(name, used):
    cleaned = re.sub(r"[\[\]:*?/\\]", "_", str(name or "Sheet"))[:31] or "Sheet"
    base, suffix = cleaned, 2
    while cleaned in used:
        cleaned = "%s_%d" % (base[:28], suffix)
        suffix += 1
    used.add(cleaned)
    return cleaned


def write_xlsx(path, rows):
    """把 rows 写成 xlsx。rows 为 list[list] 或 {工作表名: list[list]}。"""
    path = Path(path)
    if isinstance(rows, dict):
        sheets = list(rows.items()) or [("Sheet1", [])]
    else:
        sheets = [("Sheet1", rows or [])]
    used = set()
    sheets = [(_clean_sheet_name(name, used), data) for name, data in sheets]

    content_types = ET.Element("{%s}Types" % _CT)
    ET.SubElement(content_types, "{%s}Default" % _CT,
                  {"Extension": "rels",
                   "ContentType": "application/vnd.openxmlformats-"
                                  "package.relationships+xml"})
    ET.SubElement(content_types, "{%s}Default" % _CT,
                  {"Extension": "xml", "ContentType": "application/xml"})
    ET.SubElement(content_types, "{%s}Override" % _CT,
                  {"PartName": "/xl/workbook.xml",
                   "ContentType": "application/vnd.openxmlformats-"
                                  "officedocument.spreadsheetml.sheet.main+xml"})
    for index in range(len(sheets)):
        ET.SubElement(content_types, "{%s}Override" % _CT,
                      {"PartName": "/xl/worksheets/sheet%d.xml" % (index + 1),
                       "ContentType": "application/vnd.openxmlformats-"
                                      "officedocument.spreadsheetml."
                                      "worksheet+xml"})
    rels = ET.Element("{%s}Relationships" % _REL)
    ET.SubElement(rels, "{%s}Relationship" % _REL,
                  {"Id": "rId1", "Type": _R + "/officeDocument",
                   "Target": "xl/workbook.xml"})
    workbook = ET.Element("{%s}workbook" % _S)
    sheets_node = ET.SubElement(workbook, "{%s}sheets" % _S)
    workbook_rels = ET.Element("{%s}Relationships" % _REL)
    for index, (name, _data) in enumerate(sheets):
        rid = "rId%d" % (index + 1)
        ET.SubElement(sheets_node, "{%s}sheet" % _S,
                      {"name": name, "sheetId": str(index + 1),
                       "{%s}id" % _R: rid})
        ET.SubElement(workbook_rels, "{%s}Relationship" % _REL,
                      {"Id": rid, "Type": _R + "/worksheet",
                       "Target": "worksheets/sheet%d.xml" % (index + 1)})

    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(str(path), "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _xml_bytes(content_types))
        zf.writestr("_rels/.rels", _xml_bytes(rels))
        zf.writestr("xl/workbook.xml", _xml_bytes(workbook))
        zf.writestr("xl/_rels/workbook.xml.rels", _xml_bytes(workbook_rels))
        for index, (_name, data) in enumerate(sheets):
            zf.writestr("xl/worksheets/sheet%d.xml" % (index + 1),
                        _sheet_xml(data))
    return path


# ---------- 工具层 ----------
def _resolve(args, write, cfg):
    from .files import resolve_path
    raw = args.get("path") or args.get("file") or ""
    if not str(raw).strip():
        return None, "没说文件路径。给 path，比如「报告.docx」或「桌面/表格.xlsx」。"
    return resolve_path(raw, write=write, cfg=cfg)


def _format_rows(rows):
    lines = []
    for row in rows:
        lines.append("\t".join("" if cell is None else str(cell)
                               for cell in row))
    return "\n".join(lines)


def tool_read_document(args, cfg=None):
    """读文档：docx 段落、xlsx 各工作表行、txt/md/csv 原文。"""
    args = args or {}
    path, err = _resolve(args, write=False, cfg=cfg)
    if path is None:
        return err
    if not path.is_file():
        return "文件不存在：%s" % path
    suffix = path.suffix.lower()
    try:
        if suffix == ".docx":
            text = read_docx(path)
        elif suffix == ".xlsx":
            sheets = read_xlsx(path)
            if not sheets:
                return "这个 xlsx 里没有工作表：%s" % path
            text = "\n\n".join("【工作表：%s】\n%s" % (name, _format_rows(rows))
                               for name, rows in sheets.items())
        elif suffix in _TEXT_SUFFIXES:
            text = path.read_bytes().decode("utf-8", errors="replace")
        else:
            return ("还不支持读 %s 格式。现在能读 .docx、.xlsx、.txt、.md、.csv。"
                    % (suffix or "无扩展名"))
    except ValueError as e:
        return str(e)
    except Exception as e:
        return "读文档失败：%s（%s）" % (path, e)
    if len(text) > _MAX_READ_CHARS:
        text = text[:_MAX_READ_CHARS] + "\n……（太长，只显示前 %d 个字符）" \
            % _MAX_READ_CHARS
    return text if text.strip() else "（文档是空的：%s）" % path


def _rows_from_args(args):
    rows = args.get("rows")
    if rows is None:
        rows = args.get("data")
    if isinstance(rows, str):
        return list(csv.reader(io.StringIO(rows)))
    if rows is not None:
        return rows
    text = args.get("text")
    if text is None:
        text = args.get("content")
    if text is not None:
        return list(csv.reader(io.StringIO(str(text))))
    return None


def tool_write_document(args, cfg=None):
    """写文档：docx 用 text（# 标题），xlsx 用 rows 或 CSV text，文本直写。"""
    args = args or {}
    path, err = _resolve(args, write=True, cfg=cfg)
    if path is None:
        return err
    suffix = path.suffix.lower()
    text = args.get("text")
    if text is None:
        text = args.get("content")
    try:
        if suffix == ".docx":
            if text is None:
                return "写 docx 需要 text（正文，# 开头是标题，换行分段）。"
            write_docx(path, str(text))
            detail = "%d 个字符" % len(str(text))
        elif suffix == ".xlsx":
            rows = _rows_from_args(args)
            if rows is None:
                return "写 xlsx 需要 rows（二维数组）或 text（CSV 文本）。"
            write_xlsx(path, rows)
            if isinstance(rows, dict):
                detail = "%d 个工作表" % len(rows)
            else:
                detail = "%d 行" % len(rows)
        elif suffix in _TEXT_SUFFIXES:
            if text is None and args.get("rows") is not None:
                buffer = io.StringIO()
                csv.writer(buffer).writerows(args["rows"])
                text = buffer.getvalue()
            if text is None:
                return "写 %s 需要 text（文本内容）。" % suffix
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(str(text), encoding="utf-8")
            detail = "%d 个字符" % len(str(text))
        else:
            return ("还不支持写 %s 格式。现在能写 .docx、.xlsx、.txt、.md、.csv。"
                    % (suffix or "无扩展名"))
    except Exception as e:
        return "写文档失败：%s（%s）" % (path, e)
    return "已写入文档：%s（%s）" % (path, detail)
