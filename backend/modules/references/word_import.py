"""Bounded DOCX text extraction. No macros, network, embedded objects or file writes."""
from io import BytesIO
from zipfile import BadZipFile, ZipFile
import xml.etree.ElementTree as ET

from backend.core.errors import ApiError
from backend.modules.references.schemas import MAX_REFERENCE_CHARS

MAX_WORD_BYTES = 5 * 1024 * 1024
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class PlainWordTree(ET.TreeBuilder):
    def doctype(self, *args):
        # Also rejects UTF-16 DTD/entity payloads before entity expansion.
        raise ValueError("DTD forbidden")


def extract_word(raw: bytes, filename: str) -> dict:
    if not filename.lower().endswith(".docx"):
        raise ApiError(422, "WORD_FORMAT_UNSUPPORTED", "请将 Word 文档另存为 .docx 后导入（不支持旧版 .doc）")
    if len(raw) > MAX_WORD_BYTES:
        raise ApiError(413, "WORD_TOO_LARGE", "Word 文件最多 5 MiB")
    try:
        with ZipFile(BytesIO(raw)) as archive:
            entries = archive.infolist()
            if (len(entries) > 300 or len({e.filename for e in entries}) != len(entries)
                    or sum(e.file_size for e in entries) > 8 * 1024 * 1024
                    or any(e.flag_bits & 1 or "vbaproject" in e.filename.lower() for e in entries)):
                raise ValueError()
            if "[Content_Types].xml" not in archive.namelist():
                raise ValueError()
            info = archive.getinfo("word/document.xml")
            if info.file_size > 2 * 1024 * 1024:
                raise ValueError()
            xml = archive.read(info)
        if b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():
            raise ValueError()
        root = ET.fromstring(xml, parser=ET.XMLParser(target=PlainWordTree()))
        if root.tag != W + "document":
            raise ValueError()
        paragraphs = []
        for paragraph in root.iter(W + "p"):
            # Field instructions, deleted revisions and embedded objects are not text.
            parts = []
            def visit(node, depth=0):
                if depth > 40:
                    raise ValueError()
                if node.tag in (W + "del", W + "instrText", W + "object"):
                    return
                if node.tag == W + "t":
                    parts.append(node.text or "")
                elif node.tag == W + "tab":
                    parts.append("\t")
                elif node.tag in (W + "br", W + "cr"):
                    parts.append("\n")
                else:
                    for child in node:
                        visit(child, depth+1)
            visit(paragraph)
            paragraphs.append("".join(parts))
        body = "\n".join(paragraphs).strip()
        if not body or "\0" in body or len(body) > MAX_REFERENCE_CHARS:
            raise ApiError(422, "WORD_TEXT_LIMIT", "Word 正文需包含可读取文字，且不超过30000字符；请拆分长文档")
        return {"raw_text": body, "content_format": "plain",
                "notice": "已提取 Word 正文与表格中的文字，请核对后保存；图片、排版和嵌入对象未导入。"}
    except (BadZipFile, KeyError, ValueError, ET.ParseError, RuntimeError, NotImplementedError):
        raise ApiError(422, "WORD_INVALID", "无法读取此 Word 文件，请使用未加密、无宏的有效 .docx 文档") from None
