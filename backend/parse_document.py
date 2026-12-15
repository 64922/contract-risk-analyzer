"""在限时子进程内从不可信的 PDF 或 DOCX 提取结构。"""

import json
from io import BytesIO
import re
import sys
from zipfile import ZipFile

from backend.document_structure import (
    Block, InvalidDocument, MAX_BODY_CHARS, MAX_SEGMENTS, structure,
)


MAX_PAGES = 200
MAX_ZIP_ENTRIES = 512
MAX_ZIP_BYTES = 32 * 1024 * 1024
MAX_PAGE_OBJECTS = 30_000
MAX_MEMORY = 384 * 1024 * 1024


def docx_table_rows(table):
    from docx.text.paragraph import Paragraph

    for row in table.rows:
        cells = []
        for cell in row.cells:
            pieces = []
            for item in cell.iter_inner_content():
                if isinstance(item, Paragraph):
                    pieces.append(item.text)
                else:
                    pieces.extend(docx_table_rows(item))
            cells.append("\n".join(pieces).strip())
        yield " | ".join(cells)


def docx_blocks(data: bytes):
    from docx import Document
    from docx.text.paragraph import Paragraph

    if data.startswith(bytes.fromhex("d0cf11e0a1b11ae1")):
        raise InvalidDocument("无法读取加密或旧版 Word 文件，请另存为未加密的 DOCX 后重试。")
    if not data.startswith(b"PK\x03\x04"):
        raise InvalidDocument("文件内容与 DOCX 格式不符，请重新选择。")
    with ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        if any(entry.flag_bits & 1 for entry in entries):
            raise InvalidDocument("DOCX 已加密，请解密后重试。")
        if len(entries) > MAX_ZIP_ENTRIES or sum(entry.file_size for entry in entries) > MAX_ZIP_BYTES:
            raise InvalidDocument("DOCX 解包超过解析上限，请拆分或压缩资源后重试。")
        if "[Content_Types].xml" not in archive.namelist() or "_rels/.rels" not in archive.namelist():
            raise InvalidDocument("文件内容与 DOCX 格式不符，请重新选择。")
    document = Document(BytesIO(data))
    for index, item in enumerate(document.iter_inner_content(), start=1):
        if isinstance(item, Paragraph):
            style = item.style
            heading = style is not None and (style.style_id.startswith("Heading") or style.style_id == "Title")
            yield Block(item.text, "heading" if heading else "paragraph", paragraph=index)
        else:
            for row in docx_table_rows(item):
                yield Block(row, "table", paragraph=index)


def pdf_blocks(data: bytes):
    import pdfplumber
    from pdfminer.pdfdocument import PDFEncryptionError
    from pdfplumber.utils.exceptions import PdfminerException

    if not re.match(rb"%PDF-\d\.\d[\r\n]", data):
        raise InvalidDocument("文件内容与 PDF 格式不符，请重新选择。")
    try:
        with pdfplumber.open(BytesIO(data)) as document:
            if document.doc.encryption:
                raise InvalidDocument("PDF 已加密，请解密后重试。")
            if len(document.pages) > MAX_PAGES:
                raise InvalidDocument("PDF 超过 200 页，请拆分后重试。")
            for page in document.pages:
                if sum(map(len, page.objects.values())) > MAX_PAGE_OBJECTS:
                    raise InvalidDocument("PDF 单页对象超过解析上限，请简化页面后重试。")
                tables = page.find_tables()
                boxes = [table.bbox for table in tables]
                visible = page.filter(lambda obj: obj["object_type"] == "char" and not any(
                    x0 <= (obj["x0"] + obj["x1"]) / 2 <= x1
                    and top <= (obj["top"] + obj["bottom"]) / 2 <= bottom
                    for x0, top, x1, bottom in boxes
                ))
                content = [(line["top"], Block(line["text"], page=page.page_number))
                           for line in visible.extract_text_lines(return_chars=False)]
                for table in tables:
                    rows = (" | ".join((cell or "").strip() for cell in row) for row in table.extract())
                    content.append((table.bbox[1], Block("\n".join(rows), "table", page=page.page_number)))
                for _, block in sorted(content, key=lambda entry: entry[0]):
                    yield block
                page.close()
    except PdfminerException as error:
        if isinstance(error.__context__, PDFEncryptionError):
            raise InvalidDocument("PDF 已加密，请解密后重试。") from error
        raise


def extract(data: bytes, format: str) -> dict:
    blocks = []
    parts = []
    position = 0
    source = pdf_blocks(data) if format == "pdf" else docx_blocks(data)
    for block in source:
        if not block.text.strip(" |\n\r\t"):
            continue
        if position + len(block.text) > MAX_BODY_CHARS or len(blocks) >= MAX_SEGMENTS:
            raise InvalidDocument("合同正文或段落超过解析上限，请拆分后重试。")
        blocks.append((position, block))
        parts.append(block.text)
        position += len(block.text) + 1
    body = "\n".join(parts)
    if not any(char.isalnum() for char in re.sub(r"\(cid:\d+\)", "", body)):
        raise InvalidDocument("文件没有可读取的正文。若为扫描件，请先转换为可搜索的文本 PDF。")
    return {"body": body, "parsed": structure(body, blocks)}


def limit_memory():
    if sys.platform != "win32":
        import resource

        _, hard = resource.getrlimit(resource.RLIMIT_AS)
        limit = MAX_MEMORY if hard == resource.RLIM_INFINITY else min(MAX_MEMORY, hard)
        resource.setrlimit(resource.RLIMIT_AS, (limit, hard))
        return

    from ctypes import Structure, WinDLL, byref, c_longlong, c_size_t, c_ulonglong, sizeof
    from ctypes.wintypes import BOOL, DWORD, HANDLE, LPCWSTR, LPVOID

    class BasicLimits(Structure):
        _fields_ = [
            ("process_time", c_longlong), ("job_time", c_longlong), ("flags", DWORD),
            ("minimum", c_size_t), ("maximum", c_size_t), ("processes", DWORD),
            ("affinity", c_size_t), ("priority", DWORD), ("scheduling", DWORD),
        ]

    class ExtendedLimits(Structure):
        _fields_ = [
            ("basic", BasicLimits), ("io_counters", c_ulonglong * 6),
            ("process_memory", c_size_t), ("job_memory", c_size_t),
            ("peak_process_memory", c_size_t), ("peak_job_memory", c_size_t),
        ]

    # Windows Job Object 对解析子进程限制提交内存，阻止压缩流耗尽主服务内存。
    kernel = WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [LPVOID, LPCWSTR]
    kernel.CreateJobObjectW.restype = HANDLE
    kernel.SetInformationJobObject.argtypes = [HANDLE, DWORD, LPVOID, DWORD]
    kernel.SetInformationJobObject.restype = BOOL
    kernel.GetCurrentProcess.restype = HANDLE
    kernel.AssignProcessToJobObject.argtypes = [HANDLE, HANDLE]
    kernel.AssignProcessToJobObject.restype = BOOL
    handle = kernel.CreateJobObjectW(None, None)
    limits = ExtendedLimits()
    limits.basic.flags = 0x100  # JOB_OBJECT_LIMIT_PROCESS_MEMORY
    limits.process_memory = MAX_MEMORY
    if (not handle or not kernel.SetInformationJobObject(handle, 9, byref(limits), sizeof(limits))
            or not kernel.AssignProcessToJobObject(handle, kernel.GetCurrentProcess())):
        raise InvalidDocument("当前环境无法限制解析资源，请检查本机服务后重试。")
    # 子进程退出时由系统关闭句柄。


def main():
    try:
        limit_memory()
        data = extract(sys.stdin.buffer.read(), sys.argv[1])
    except MemoryError:
        data = {"error": "文件超过解析内存上限，请拆分或简化后重试。"}
    except InvalidDocument as error:
        data = {"error": str(error)}
    except Exception:
        # 解析器异常文本可能包含原文和包内路径。
        data = {"error": "无法解析文件正文，请确认文件可正常打开并重新选择。"}
    sys.stdout.buffer.write(json.dumps(data, ensure_ascii=False).encode("utf-8"))


if __name__ == "__main__":
    main()
