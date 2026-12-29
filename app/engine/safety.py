from __future__ import annotations

import io
import zipfile
from pathlib import Path

from app.config import (
    MAX_COMPRESSION_RATIO,
    MAX_SINGLE_ENTRY_BYTES,
    MAX_UNCOMPRESSED_BYTES,
    MAX_UPLOAD_BYTES,
    MAX_ZIP_FILES,
)
from app.engine.xmlutil import parse_xml


class DocxSafetyError(ValueError):
    pass


DOCX_MAIN_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
)
MACRO_NAME_MARKERS = (
    "vbaproject",
    "vbadata",
    "macrosheet",
    "/macros/",
)
MACRO_CONTENT_MARKERS = (
    "macroenabled",
    "vbaproject",
    "vbadata",
    "macrosheet",
)
UNREADABLE_DOCX_DETAIL = "這個檔案不是可讀的 Word .docx，請重新匯出後再上傳。"


def _norm_name(name: str) -> str:
    return name.replace("\\", "/").lstrip("/")


def _macro_part_name(name: str) -> bool:
    lower = _norm_name(name).lower()
    if lower.endswith(".docm") or lower.endswith(".dotm"):
        return True
    return any(marker in lower for marker in MACRO_NAME_MARKERS)


def _check_content_types(data: bytes) -> None:
    try:
        root = parse_xml(data)
    except Exception as exc:
        raise DocxSafetyError(UNREADABLE_DOCX_DETAIL) from exc
    main_type = None
    for el in root:
        content_type = (el.get("ContentType") or "").strip()
        lowered = content_type.lower()
        if any(marker in lowered for marker in MACRO_CONTENT_MARKERS):
            raise DocxSafetyError("拒絕含巨集的文件")
        part_name = _norm_name(el.get("PartName") or "").lower()
        if part_name in {"word/document.xml", "/word/document.xml"}:
            main_type = lowered
        if _macro_part_name(el.get("PartName") or ""):
            raise DocxSafetyError("拒絕含巨集或 vbaProject 的檔案")
    if main_type != DOCX_MAIN_CONTENT_TYPE:
        raise DocxSafetyError(UNREADABLE_DOCX_DETAIL)


def validate_filename(filename: str | None) -> str:
    if not filename:
        raise DocxSafetyError("缺少檔名")
    base = Path(filename.replace("\\", "/")).name
    lower = base.lower()
    if lower.endswith(".docm") or lower.endswith(".dotm"):
        raise DocxSafetyError("拒絕含巨集的 .docm 檔")
    if not lower.endswith(".docx"):
        raise DocxSafetyError("只接受 .docx")
    if ".." in filename.replace("\\", "/").split("/"):
        raise DocxSafetyError("非法檔名")
    return base


def validate_upload(data: bytes, filename: str | None) -> str:
    display_name = validate_filename(filename)
    if len(data) > MAX_UPLOAD_BYTES:
        raise DocxSafetyError("檔案超過 25MB 上限")
    if len(data) < 4 or data[:2] != b"PK":
        raise DocxSafetyError(UNREADABLE_DOCX_DETAIL)
    inspect_zip_bytes(data)
    return display_name


def inspect_zip_bytes(data: bytes) -> zipfile.ZipFile:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise DocxSafetyError(UNREADABLE_DOCX_DETAIL) from exc
    inspect_zip(zf)
    return zf


def inspect_zip(zf: zipfile.ZipFile) -> None:
    infos = zf.infolist()
    if len(infos) > MAX_ZIP_FILES:
        raise DocxSafetyError("壓縮檔內檔案數過多")
    names = []
    total_uncomp = 0
    total_comp = 0
    for info in infos:
        name = _norm_name(info.filename)
        if name.startswith("/") or ".." in name.split("/"):
            raise DocxSafetyError("壓縮檔含路徑穿越項目")
        if _macro_part_name(name):
            raise DocxSafetyError("拒絕含巨集或 vbaProject 的檔案")
        if info.file_size > MAX_SINGLE_ENTRY_BYTES:
            raise DocxSafetyError("壓縮檔內單一檔案過大")
        total_uncomp += info.file_size
        total_comp += max(info.compress_size, 1)
        names.append(name)
        if total_uncomp > MAX_UNCOMPRESSED_BYTES:
            raise DocxSafetyError("解壓後總大小超過上限")
    if total_comp > 0 and (total_uncomp / total_comp) > MAX_COMPRESSION_RATIO and total_uncomp > 1024 * 1024:
        raise DocxSafetyError("壓縮比異常，疑似 zip bomb")
    required = {"[Content_Types].xml", "word/document.xml"}
    if not required.issubset(set(names)):
        raise DocxSafetyError(UNREADABLE_DOCX_DETAIL)
    ctypes = zf.read("[Content_Types].xml")
    # Parse required XML with locked-down parser (XXE / DTD / network disabled).
    _check_content_types(ctypes)
    parse_xml(zf.read("word/document.xml"))
    if "word/styles.xml" in names:
        parse_xml(zf.read("word/styles.xml"))
