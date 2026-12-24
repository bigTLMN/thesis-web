from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path
from typing import Any

from lxml import etree

from app.engine.diagnostics import analyze_diagnostics, has_cjk_double_space
from app.engine.outline import (
    build_outline,
    chapter_for_paragraph,
    iter_paragraphs,
    paragraph_heading_level,
)
from app.engine.punctuation import CODE_HINT_RE, convert_chinese_punctuation, has_cjk
from app.engine.safety import inspect_zip_bytes
from app.engine.xmlutil import (
    attr,
    child,
    local,
    paragraph_field_flags,
    parse_xml,
    p_style,
    qn,
    text_of_paragraph,
    word_text_of_paragraph,
)

TWIPS_PER_MM = 1440 / 25.4
FIELD_RE = re.compile(r"\b(TOC|PAGE|NUMPAGES|SEQ|REF|PAGEREF|HYPERLINK)\b", re.I)
CAPTION_RE = re.compile(r"^(圖|表)\s*([0-9]+|[一二三四五六七八九十]+)")
CITE_RE = re.compile(r"\[(\d+)\]")
HEALTH_BREAKDOWN = (
    ("page", "頁面"),
    ("font", "字型"),
    ("heading", "標題"),
    ("paragraph", "段落"),
    ("other", "其他"),
)
_HEALTH_CATEGORY_MAP = {
    "page": "page",
    "fonts": "font",
    "font": "font",
    "headings": "heading",
    "heading": "heading",
    "body": "paragraph",
    "punct": "paragraph",
    "paragraph": "paragraph",
}
_HEALTH_ERROR_PENALTY = 8
_HEALTH_WARN_PENALTY = 3
_HEALTH_CATEGORY_PENALTY_CAP = 12

_FIELD_UPDATE_GUIDE = [
    "下載修復後的檔案，用 Microsoft Word 開啟。",
    "全選 Ctrl+A 後按 F9 更新目錄與交互參照。",
    "若出現對話框，選擇「更新整個目錄」後再儲存。",
]
_SECTION_PAGE_GUIDE = [
    "到「版面配置 → 分隔設定 → 分節符號(下一頁)」分開前言與正文。",
    "雙擊頁尾，取消「連結到前一節」，避免頁碼互相帶動。",
    "再到「插入 → 頁碼 → 頁碼格式」，前言用羅馬數字、正文用阿拉伯數字。",
]
_CAPTION_GUIDE = [
    "依出現順序核對圖／表編號是否從 1 起連續、沒有跳號或重複。",
    "改用「參考資料 → 插入題注」，把「圖 1」「表 1」改成阿拉伯數字。",
    "全選 Ctrl+A 後按 F9，更新題注、交互參照與圖表目錄。",
]
_CAPTION_CONTINUITY_GUIDE = [
    "依出現順序核對圖／表編號是否從 1 起連續、沒有跳號或重複。",
    "改用 Word「參考資料 → 插入標號」，讓圖表編號成為可更新的題注。",
    "全選 Ctrl+A 後按 F9，更新題注、交互參照與圖表目錄。",
]
_CITE_GUIDE = [
    "用尋找功能檢查正文 [1]、[2] 是否從 1 起連續。",
    "對照參考文獻清單，補上缺號或改正錯號，不要整份自動重編。",
    "若使用 Word 文獻管理，更新功能變數後再核對一次。",
]
_PRESERVE_TABLE_GUIDE = [
    "系統會原樣保留複雜表格，修復後請先核對合併儲存格與框線。",
    "點選表格，用「表格設計／版面配置」檢查欄寬與列高。",
    "必要時使用自動調整，避免表格跨頁斷裂。",
]
_PRESERVE_IMAGE_GUIDE = [
    "系統會原樣保留圖片，修復後請確認位置與文繞圖。",
    "點選圖片，到「圖片格式 → 文繞圖」調整與正文的距離。",
    "核對圖說是否緊接在圖片下方，編號是否正確。",
]
_PRESERVE_MATH_GUIDE = [
    "系統會原樣保留方程式，請在 Word 中雙擊確認顯示正常。",
    "若變成亂碼，改用「插入 → 方程式」重新輸入。",
    "核對方程式編號是否與正文引用一致。",
]
_PRESERVE_TEXTBOX_GUIDE = [
    "系統會原樣保留文字方塊，修復後請檢查是否被版面擠壓。",
    "點選文字方塊，調整位置與文繞圖。",
    "內容若應屬正文，可改貼回一般段落後刪除文字方塊。",
]
_PAGE_MANUAL_GUIDE = [
    "到「版面配置 → 邊界／紙張大小」核對 A4 與系所邊界。",
    "若文件沒有分節，先用「分隔設定 → 分節符號(下一頁)」補上結構。",
    "各節分別設定後，再檢查頁首頁尾是否仍連到前一節。",
]
_STYLE_MANUAL_GUIDE = [
    "到「常用 → 樣式」檢查標題與內文是否套用正確樣式。",
    "右鍵樣式選「修改」，分開設定中文與英文字型、字級。",
    "套用後再全選，確認沒有殘留的直接格式覆蓋樣式。",
]
_DEFAULT_MANUAL_GUIDE = [
    "此項無法安全自動修復，請用 Microsoft Word 開啟檔案後手動處理。",
    "依畫面上的目前值與規則值，對應修改格式或編號。",
    "完成後儲存，必要時全選 Ctrl+A 再按 F9 更新功能變數。",
]

_MANUAL_GUIDES: dict[str, list[str]] = {
    "page-missing-sect": _PAGE_MANUAL_GUIDE,
    "sections-count": _SECTION_PAGE_GUIDE,
    "sections-pgnum": _SECTION_PAGE_GUIDE,
    "fields-update-hint": _FIELD_UPDATE_GUIDE,
    "fields-present": _FIELD_UPDATE_GUIDE,
    "fields-punct-update-hint": _FIELD_UPDATE_GUIDE,
    "preserve-table": _PRESERVE_TABLE_GUIDE,
    "preserve-image": _PRESERVE_IMAGE_GUIDE,
    "preserve-math": _PRESERVE_MATH_GUIDE,
    "preserve-textbox": _PRESERVE_TEXTBOX_GUIDE,
    "caption-圖": _CAPTION_GUIDE,
    "caption-表": _CAPTION_GUIDE,
    "caption-format": _CAPTION_GUIDE,
    "caption.numbering_continuity": _CAPTION_CONTINUITY_GUIDE,
    "cite-seq": _CITE_GUIDE,
}
_CATEGORY_MANUAL_GUIDES: dict[str, list[str]] = {
    "page": _PAGE_MANUAL_GUIDE,
    "sections": _SECTION_PAGE_GUIDE,
    "fields": _FIELD_UPDATE_GUIDE,
    "captions": _CAPTION_GUIDE,
    "citations": _CITE_GUIDE,
    "preserve": _PRESERVE_TABLE_GUIDE,
    "styles": _STYLE_MANUAL_GUIDE,
    "fonts": _STYLE_MANUAL_GUIDE,
    "headings": _STYLE_MANUAL_GUIDE,
    "body": _STYLE_MANUAL_GUIDE,
    "punct": [
        "功能變數或特殊範圍內的標點請在 Word 中手動改成全形。",
        "一般正文可用尋找取代，但跳過數字、英文與網址。",
        "改完後全選 Ctrl+A 再按 F9，確認目錄文字沒有被誤改。",
    ],
}


def _manual_guide_for(rule_id: str, category: str) -> list[str] | None:
    steps = _MANUAL_GUIDES.get(str(rule_id or "")) or _CATEGORY_MANUAL_GUIDES.get(str(category or ""))
    if steps:
        return list(steps[:3])
    return list(_DEFAULT_MANUAL_GUIDE)


def mm_from_twips(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        return round(int(value) / TWIPS_PER_MM, 2)
    except ValueError:
        return None


def half_points_to_pt(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        return int(value) / 2
    except ValueError:
        return None


def _finding(
    *,
    severity: str,
    category: str,
    message: str,
    current: Any = None,
    expected: Any = None,
    autofixable: bool = False,
    paragraph: int | None = None,
    chapter: str | None = None,
    section: int | None = None,
    rule_id: str,
) -> dict[str, Any]:
    para = "-" if paragraph is None else str(paragraph)
    sect = "-" if section is None else str(section)
    finding = {
        "id": f"{category}-{rule_id}-p{para}-s{sect}",
        "rule_id": rule_id,
        "severity": severity,
        "category": category,
        "location": {
            "paragraph": paragraph,
            "chapter": chapter,
            "section": section,
        },
        "message": message,
        "current": None if current is None else str(current),
        "expected": None if expected is None else str(expected),
        "autofixable": autofixable,
        "manual_guide": None if autofixable else _manual_guide_for(rule_id, category),
    }
    return finding


def _open_parts(path: Path) -> tuple[zipfile.ZipFile, etree._Element, etree._Element | None, list[str]]:
    data = path.read_bytes()
    zf = inspect_zip_bytes(data)
    names = [i.filename.replace("\\", "/") for i in zf.infolist()]
    document = parse_xml(zf.read("word/document.xml"))
    styles = parse_xml(zf.read("word/styles.xml")) if "word/styles.xml" in names else None
    return zf, document, styles, names


def _health_bucket(category: str | None) -> str:
    return _HEALTH_CATEGORY_MAP.get(str(category or ""), "other")


def _health_raw_penalty(errors: int, warns: int) -> int:
    return errors * _HEALTH_ERROR_PENALTY + warns * _HEALTH_WARN_PENALTY


def _health_capped_penalty(errors: int, warns: int) -> int:
    return min(_HEALTH_CATEGORY_PENALTY_CAP, _health_raw_penalty(errors, warns))


def _health_grade(score: int) -> tuple[str, str]:
    if score >= 90:
        return "A", "格式優良"
    if score >= 75:
        return "B", "大致合規"
    if score >= 60:
        return "C", "建議調整"
    return "D", "需重點修正"


def compute_health_score(findings: list[dict]) -> dict[str, Any]:
    counts = {"error": 0, "warn": 0, "info": 0, "autofixable": 0, "total": 0}
    buckets = {
        key: {"key": key, "label": label, "count": 0, "errors": 0, "warns": 0, "score": 100}
        for key, label in HEALTH_BREAKDOWN
    }
    for finding in findings or []:
        counts["total"] += 1
        severity = finding.get("severity")
        if severity in {"error", "warn", "info"}:
            counts[severity] += 1
        if finding.get("autofixable"):
            counts["autofixable"] += 1
        bucket = buckets[_health_bucket(finding.get("category"))]
        bucket["count"] += 1
        if severity == "error":
            bucket["errors"] += 1
        elif severity == "warn":
            bucket["warns"] += 1
    total_penalty = 0
    breakdown = []
    for key, _label in HEALTH_BREAKDOWN:
        row = buckets[key]
        penalty = _health_capped_penalty(row["errors"], row["warns"])
        total_penalty += penalty
        row["score"] = max(0, min(100, 100 - penalty))
        breakdown.append(row)
    score = max(0, min(100, 100 - total_penalty))
    grade, label = _health_grade(score)
    return {
        "score": score,
        "grade": grade,
        "label": label,
        "counts": counts,
        "breakdown": breakdown,
    }


def _uniquify_finding_ids(findings: list[dict[str, Any]]) -> None:
    seen: dict[str, int] = {}
    for finding in findings:
        base = finding["id"]
        count = seen.get(base, 0)
        seen[base] = count + 1
        if count:
            finding["id"] = f"{base}-{count}"


def _rfonts_values(rpr: etree._Element | None) -> dict[str, str | None]:
    rf = child(rpr, "w:rFonts") if rpr is not None else None
    return {
        "eastAsia": attr(rf, "w:eastAsia"),
        "ascii": attr(rf, "w:ascii"),
        "hAnsi": attr(rf, "w:hAnsi"),
    }


def _rfonts_has_theme(rpr: etree._Element | None) -> bool:
    rf = child(rpr, "w:rFonts") if rpr is not None else None
    if rf is None:
        return False
    for key in rf.attrib:
        if etree.QName(key).localname.lower().endswith("theme"):
            return True
    return False


def inspect_docx(path: str | Path, rules: dict[str, Any], phase: str = "inspect") -> dict[str, Any]:
    path = Path(path)
    zf, document, styles, names = _open_parts(path)
    try:
        findings: list[dict[str, Any]] = []
        outline = build_outline(document, styles)
        paragraphs = iter_paragraphs(document)
        preview = []
        for i, p in enumerate(paragraphs[:400]):
            preview.append(
                {
                    "index": i,
                    "style": p_style(p),
                    "text": text_of_paragraph(p)[:500],
                    "chapter": chapter_for_paragraph(outline, i),
                }
            )

        findings.extend(_check_page(document, rules))
        findings.extend(_check_styles(styles, rules))
        findings.extend(_check_body_runs(paragraphs, outline, rules, styles))
        findings.extend(_check_headings(paragraphs, outline, styles, rules))
        findings.extend(_check_punctuation(paragraphs, outline, rules))
        findings.extend(_check_sections(document, names, zf, rules, outline))
        findings.extend(_check_fields_and_objects(document, zf, names))
        findings.extend(_check_captions_and_citations(paragraphs, outline, rules))
        diagnostics = analyze_diagnostics(paragraphs, outline)
        findings.extend(_caption_continuity_findings(diagnostics, outline))
        _uniquify_finding_ids(findings)

        summary = {
            "error": sum(1 for f in findings if f["severity"] == "error"),
            "warn": sum(1 for f in findings if f["severity"] == "warn"),
            "info": sum(1 for f in findings if f["severity"] == "info"),
            "autofixable": sum(1 for f in findings if f["autofixable"]),
        }
        return {
            "phase": phase,
            "findings": findings,
            "summary": summary,
            "outline": outline,
            "preview": preview,
            "paragraph_count": len(paragraphs),
            "health_score": compute_health_score(findings),
            "diagnostics": diagnostics,
        }
    finally:
        zf.close()


def _check_page(document: etree._Element, rules: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    page = rules["page"]
    sects = list(document.findall(".//" + qn("w:sectPr")))
    if not sects:
        out.append(
            _finding(
                severity="error",
                category="page",
                message="找不到分節屬性 sectPr，無法確認紙張與邊界。",
                autofixable=False,
                rule_id="page-missing-sect",
            )
        )
        return out
    for i, sect in enumerate(sects):
        pgsz = child(sect, "w:pgSz")
        w = attr(pgsz, "w:w")
        h = attr(pgsz, "w:h")
        # A4 is 11906 x 16838 twips
        if w and h:
            ww, hh = int(w), int(h)
            if abs(ww - 11906) > 40 or abs(hh - 16838) > 40:
                out.append(
                    _finding(
                        severity="error",
                        category="page",
                        message="紙張尺寸不是 A4。",
                        current=f"{ww}x{hh} twips",
                        expected="A4 (11906x16838)",
                        autofixable=True,
                        section=i,
                        rule_id="page-size",
                    )
                )
        pgmar = child(sect, "w:pgMar")
        expected = {
            "w:top": page["margin_top_mm"],
            "w:bottom": page["margin_bottom_mm"],
            "w:left": page["margin_left_mm"],
            "w:right": page["margin_right_mm"],
        }
        labels = {"w:top": "上", "w:bottom": "下", "w:left": "左", "w:right": "右"}
        for key, mm in expected.items():
            current = mm_from_twips(attr(pgmar, key) if pgmar is not None else None)
            if current is None or abs(current - float(mm)) > 0.6:
                out.append(
                    _finding(
                        severity="error",
                        category="page",
                        message=f"第 {i + 1} 節{labels[key]}邊界不符合規則。",
                        current=f"{current} mm" if current is not None else "未設定",
                        expected=f"{mm} mm",
                        autofixable=True,
                        section=i,
                        rule_id=f"margin-{key.split(':')[1]}",
                    )
                )
    return out


def _style_by_id(styles: etree._Element | None, style_id: str) -> etree._Element | None:
    if styles is None:
        return None
    for st in styles.findall(qn("w:style")):
        if attr(st, "w:styleId") == style_id:
            return st
    return None


def _check_styles(styles: etree._Element | None, rules: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    fonts = rules["fonts"]
    body = rules["body"]
    if styles is None:
        out.append(
            _finding(
                severity="warn",
                category="styles",
                message="缺少 styles.xml，將改檢查文件內 run 屬性。",
                autofixable=True,
                rule_id="styles-missing",
            )
        )
        return out
    defaults = styles.find(qn("w:docDefaults"))
    rpr = None
    ppr = None
    if defaults is not None:
        rpr_default = child(defaults, "w:rPrDefault")
        rpr = child(rpr_default, "w:rPr") if rpr_default is not None else None
        ppr_default = child(defaults, "w:pPrDefault")
        ppr = child(ppr_default, "w:pPr") if ppr_default is not None else None
    fv = _rfonts_values(rpr)
    theme_override = _rfonts_has_theme(rpr)
    if fv["eastAsia"] != fonts["eastAsia"] or fv["ascii"] != fonts["ascii"] or theme_override:
        current = f"eastAsia={fv['eastAsia']}, ascii={fv['ascii']}"
        if theme_override:
            current += ", theme=覆蓋明確字型"
        out.append(
            _finding(
                severity="error",
                category="fonts",
                message="文件預設字型未分離中英文字型。",
                current=current,
                expected=f"eastAsia={fonts['eastAsia']}, ascii={fonts['ascii']}",
                autofixable=True,
                rule_id="docdefaults-fonts",
            )
        )
    elif styles is not None:
        for nested_rpr in styles.findall(".//" + qn("w:rPr")):
            if _rfonts_has_theme(nested_rpr):
                out.append(
                    _finding(
                        severity="error",
                        category="fonts",
                        message="樣式字型仍帶有主題字型屬性，Word 可能不套用明確字型。",
                        current="rFonts 含 *Theme",
                        expected=f"eastAsia={fonts['eastAsia']}, ascii={fonts['ascii']}",
                        autofixable=True,
                        rule_id="run-fonts",
                    )
                )
                break
    sz = half_points_to_pt(attr(child(rpr, "w:sz"), "w:val") if rpr is not None else None)
    if sz is None or abs(sz - float(body["size_pt"])) > 0.1:
        out.append(
            _finding(
                severity="error",
                category="body",
                message="文件預設內文字級不符合規則。",
                current=f"{sz} pt" if sz is not None else "未設定",
                expected=f"{body['size_pt']} pt",
                autofixable=True,
                rule_id="docdefaults-size",
            )
        )
    spacing = child(ppr, "w:spacing") if ppr is not None else None
    line = attr(spacing, "w:line")
    rule = attr(spacing, "w:lineRule") or "auto"
    expected_line = str(int(float(body["line_spacing"]) * 240))
    if line != expected_line or (body.get("line_rule", "auto") == "auto" and rule not in {None, "auto"}):
        out.append(
            _finding(
                severity="warn",
                category="body",
                message="文件預設行距不符合規則。",
                current=f"line={line}, rule={rule}",
                expected=f"line={expected_line}, rule=auto（{body['line_spacing']} 倍）",
                autofixable=True,
                rule_id="docdefaults-spacing",
            )
        )
    return out


def _run_rpr(run: etree._Element) -> etree._Element | None:
    return child(run, "w:rPr")


def _check_body_runs(paragraphs, outline, rules, styles=None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    fonts = rules["fonts"]
    body = rules["body"]
    checked = 0
    mismatches_font = 0
    mismatches_size = 0
    sample_para = None
    for i, p in enumerate(paragraphs):
        text = text_of_paragraph(p).strip()
        if not text:
            continue
        if paragraph_heading_level(p, styles):
            continue
        for run in p.findall(qn("w:r")):
            rtext = "".join(t.text or "" for t in run.findall(".//" + qn("w:t")))
            if not rtext.strip():
                continue
            rpr = _run_rpr(run)
            fv = _rfonts_values(rpr)
            theme_override = _rfonts_has_theme(rpr)
            sz = half_points_to_pt(attr(child(rpr, "w:sz"), "w:val") if rpr is not None else None)
            checked += 1
            sample_para = i
            if theme_override:
                mismatches_font += 1
            if has_cjk(rtext):
                if fv["eastAsia"] not in {None, fonts["eastAsia"]} or fv["eastAsia"] is None:
                    mismatches_font += 1
            if fv["ascii"] not in {None, fonts["ascii"]} and any(c.isascii() and c.isalpha() for c in rtext):
                mismatches_font += 1
            if sz is not None and abs(sz - float(body["size_pt"])) > 0.1:
                mismatches_size += 1
            if checked >= 80:
                break
        ppr = child(p, "w:pPr")
        if _rfonts_has_theme(child(ppr, "w:rPr") if ppr is not None else None):
            mismatches_font += 1
            sample_para = i
        if checked >= 80:
            break
    if mismatches_font:
        out.append(
            _finding(
                severity="error",
                category="fonts",
                message="內文 run 的中英文字型未依規則分離（eastAsia / ascii）。",
                current=f"{mismatches_font} 處抽樣不符",
                expected=f"{fonts['eastAsia']} / {fonts['ascii']}",
                autofixable=True,
                paragraph=sample_para,
                chapter=chapter_for_paragraph(outline, sample_para or 0),
                rule_id="run-fonts",
            )
        )
    if mismatches_size:
        out.append(
            _finding(
                severity="error",
                category="body",
                message="內文字級不符合規則。",
                current=f"{mismatches_size} 處抽樣不符",
                expected=f"{body['size_pt']} pt",
                autofixable=True,
                paragraph=sample_para,
                chapter=chapter_for_paragraph(outline, sample_para or 0),
                rule_id="run-size",
            )
        )
    # paragraph spacing sample
    spacing_bad = 0
    expected_line = str(int(float(body["line_spacing"]) * 240))
    for i, p in enumerate(paragraphs[:60]):
        text = text_of_paragraph(p).strip()
        if not text or paragraph_heading_level(p, styles):
            continue
        ppr = child(p, "w:pPr")
        spacing = child(ppr, "w:spacing") if ppr is not None else None
        line = attr(spacing, "w:line")
        line_rule = attr(spacing, "w:lineRule") or "auto"
        expected_rule = body.get("line_rule") or "auto"
        if line and (line != expected_line or line_rule != expected_rule):
            spacing_bad += 1
    if spacing_bad:
        out.append(
            _finding(
                severity="warn",
                category="body",
                message="部分內文段落行距與規則不符。",
                current=f"{spacing_bad} 段",
                expected=f"{body['line_spacing']} 倍行高",
                autofixable=True,
                rule_id="para-spacing",
            )
        )
    return out


def _heading_style_ids(level: int) -> list[str]:
    return [f"Heading{level}", f"heading{level}", str(level), f"標題{level}", f"标题{level}"]


def _check_headings(paragraphs, outline, styles, rules) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for spec in rules.get("headings", []):
        level = int(spec["level"])
        expected_sz = float(spec["size_pt"])
        expect_bold = bool(spec.get("bold", True))
        style_el = None
        if styles is not None:
            for sid in _heading_style_ids(level):
                style_el = _style_by_id(styles, sid)
                if style_el is not None:
                    break
        if style_el is not None:
            rpr = child(style_el, "w:rPr")
            sz = half_points_to_pt(attr(child(rpr, "w:sz"), "w:val") if rpr is not None else None)
            bold_el = child(rpr, "w:b") if rpr is not None else None
            is_bold = bold_el is not None and attr(bold_el, "w:val") not in {"0", "false", "off"}
            if sz is None or abs(sz - expected_sz) > 0.1 or (expect_bold and not is_bold):
                out.append(
                    _finding(
                        severity="error",
                        category="headings",
                        message=f"標題 {level} 樣式字級或粗體不符合規則。",
                        current=f"size={sz}, bold={is_bold}",
                        expected=f"size={expected_sz} pt, bold={expect_bold}",
                        autofixable=True,
                        rule_id=f"heading-style-{level}",
                    )
                )
        # direct formatting on heading paragraphs
        for i, p in enumerate(paragraphs):
            if paragraph_heading_level(p, styles) != level:
                continue
            text = text_of_paragraph(p).strip()
            size_flagged = False
            bold_flagged = False
            for run in p.findall(qn("w:r")):
                rpr = _run_rpr(run)
                if rpr is None:
                    continue
                sz = half_points_to_pt(attr(child(rpr, "w:sz"), "w:val"))
                bold_el = child(rpr, "w:b")
                is_bold = bold_el is not None and attr(bold_el, "w:val") not in {"0", "false", "off"}
                if not size_flagged and sz is not None and abs(sz - expected_sz) > 0.1:
                    out.append(
                        _finding(
                            severity="warn",
                            category="headings",
                            message=f"標題段落直接格式字級不符：{text[:40]}",
                            current=f"{sz} pt",
                            expected=f"{expected_sz} pt",
                            autofixable=True,
                            paragraph=i,
                            chapter=text,
                            rule_id=f"heading-run-size-{level}",
                        )
                    )
                    size_flagged = True
                if not bold_flagged and expect_bold and bold_el is not None and not is_bold:
                    out.append(
                        _finding(
                            severity="warn",
                            category="headings",
                            message=f"標題段落未套用粗體：{text[:40]}",
                            current="非粗體",
                            expected="粗體",
                            autofixable=True,
                            paragraph=i,
                            chapter=text,
                            rule_id=f"heading-run-bold-{level}",
                        )
                    )
                    bold_flagged = True
                if size_flagged and bold_flagged:
                    break
    return out


def _in_field(node: etree._Element) -> bool:
    parent = node.getparent()
    while parent is not None:
        name = local(parent)
        if name in {"fldSimple", "instrText", "hyperlink"}:
            return True
        parent = parent.getparent()
    return False


def _check_punctuation(paragraphs, outline, rules) -> list[dict[str, Any]]:
    if not rules.get("punct", {}).get("enabled", True):
        return []
    out: list[dict[str, Any]] = []
    hits = 0
    first = None
    skipped_field_punct = False
    in_field_flags = paragraph_field_flags(list(paragraphs))
    for i, p in enumerate(paragraphs):
        text = word_text_of_paragraph(p)
        converted = convert_chinese_punctuation(text)
        if converted == text:
            continue
        if in_field_flags[i]:
            skipped_field_punct = True
            continue
        hits += 1
        if first is None:
            first = i
        if hits >= 12:
            break
    if hits:
        out.append(
            _finding(
                severity="warn",
                category="punct",
                message="中文語境出現半形標點，可保守轉成全形（會跳過數字、英文、網址與功能變數）。",
                current=f"至少 {hits} 段",
                expected="中文全形標點",
                autofixable=True,
                paragraph=first,
                chapter=chapter_for_paragraph(outline, first or 0),
                rule_id="punct-fullwidth",
            )
        )
    elif skipped_field_punct:
        out.append(
            _finding(
                severity="info",
                category="fields",
                message="功能變數範圍內的半形標點不會自動改寫。請下載後在 Word 開啟並按 Ctrl+A、F9 更新功能變數。",
                autofixable=False,
                rule_id="fields-punct-update-hint",
            )
        )
    space_hits = 0
    space_first = None
    for i, p in enumerate(paragraphs):
        if in_field_flags[i]:
            continue
        text = word_text_of_paragraph(p)
        if not text.strip() or not has_cjk(text):
            continue
        if CODE_HINT_RE.search(text) and not has_cjk(text[:20]):
            continue
        if has_cjk_double_space(text):
            space_hits += 1
            if space_first is None:
                space_first = i
    if space_hits:
        out.append(
            _finding(
                severity="warn",
                category="punct",
                message="中文正文出現連續空白（兩個以上空格夾在中文字之間），建議改為單一全形標點或直接相連。",
                current=f"至少 {space_hits} 段",
                expected="中文字之間不要插入雙空白",
                autofixable=False,
                paragraph=space_first,
                chapter=chapter_for_paragraph(outline, space_first or 0),
                rule_id="punct-double-space",
            )
        )
    return out


def _check_sections(document, names, zf, rules, outline) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    sects = list(document.findall(".//" + qn("w:sectPr")))
    body_started = any("章" in (item["text"] or "") for item in outline)
    if len(sects) < 2 and body_started:
        out.append(
            _finding(
                severity="warn",
                category="sections",
                message="文件看起來含正文，但分節不足。前言宜用羅馬數字、正文宜用阿拉伯數字；自動插入分節風險高，僅標記。",
                current=f"{len(sects)} 節",
                expected="至少前言／正文兩節",
                autofixable=False,
                rule_id="sections-count",
            )
        )
        return out
    if len(sects) >= 2:
        fmts = []
        for sect in sects:
            pg = child(sect, "w:pgNumType")
            fmts.append(attr(pg, "w:fmt") if pg is not None else None)
        front_ok = fmts[0] in {None, "lowerRoman", "upperRoman"}
        body_ok = fmts[-1] in {None, "decimal"}
        headers_present = any(n.startswith("word/header") or n.startswith("word/footer") for n in names)
        safe = headers_present and front_ok and body_ok
        expected_front = rules["sections"]["front_page_fmt"]
        expected_body = rules["sections"]["body_page_fmt"]
        if fmts[0] != expected_front or fmts[-1] != expected_body:
            out.append(
                _finding(
                    severity="warn",
                    category="sections",
                    message="分節頁碼格式與規則不完全相符。"
                    + (" 頁首頁尾已存在，可保守寫入格式。" if safe else " 目前結構不夠安全，僅標記不自動改。"),
                    current=f"front={fmts[0]}, body={fmts[-1]}",
                    expected=f"front={expected_front}, body={expected_body}",
                    autofixable=safe,
                    rule_id="sections-pgnum",
                )
            )
    out.append(
        _finding(
            severity="info",
            category="fields",
            message="下載後請在 Word 開啟並按 Ctrl+A、F9 更新功能變數（目錄、頁碼、圖表編號）。",
            autofixable=False,
            rule_id="fields-update-hint",
        )
    )
    return out


def _check_fields_and_objects(document, zf, names) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    xml = etree.tostring(document, encoding=str)
    if FIELD_RE.search(xml) or "instrText" in xml:
        out.append(
            _finding(
                severity="info",
                category="fields",
                message="文件含 TOC/PAGE/SEQ 等功能變數，系統不會重算內容。請下載後在 Word 以 Ctrl+A、F9 更新。",
                autofixable=False,
                rule_id="fields-present",
            )
        )
    complex_tbl = 0
    for tbl in document.findall(".//" + qn("w:tbl")):
        rows = tbl.findall(qn("w:tr"))
        merges = tbl.findall(".//" + qn("w:vMerge")) + tbl.findall(".//" + qn("w:gridSpan"))
        if len(rows) >= 8 or merges:
            complex_tbl += 1
    if complex_tbl:
        out.append(
            _finding(
                severity="info",
                category="preserve",
                message="偵測到複雜表格，修復時會原樣保留。",
                current=str(complex_tbl),
                autofixable=False,
                rule_id="preserve-table",
            )
        )
    if document.find(".//" + qn("w:drawing")) is not None or any(n.startswith("word/media/") for n in names):
        out.append(
            _finding(
                severity="info",
                category="preserve",
                message="偵測到圖片，修復時會原樣保留。",
                autofixable=False,
                rule_id="preserve-image",
            )
        )
    blob = xml
    if "oMath" in blob or "m:oMath" in blob:
        out.append(
            _finding(
                severity="info",
                category="preserve",
                message="偵測到方程式，修復時會原樣保留。",
                autofixable=False,
                rule_id="preserve-math",
            )
        )
    if "w:txbx" in blob or "v:textbox" in blob:
        out.append(
            _finding(
                severity="info",
                category="preserve",
                message="偵測到文字方塊，修復時會原樣保留。",
                autofixable=False,
                rule_id="preserve-textbox",
            )
        )
    return out


def _check_captions_and_citations(paragraphs, outline, rules) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    fig_nums: list[int] = []
    tbl_nums: list[int] = []
    cites: list[int] = []
    caption_issues = []
    for i, p in enumerate(paragraphs):
        text = text_of_paragraph(p).strip()
        m = CAPTION_RE.match(text)
        if m:
            kind, num = m.group(1), m.group(2)
            if num.isdigit():
                n = int(num)
                if kind == "圖":
                    fig_nums.append(n)
                else:
                    tbl_nums.append(n)
            else:
                caption_issues.append((i, text[:40], "非阿拉伯數字編號"))
        for c in CITE_RE.findall(text):
            cites.append(int(c))
    def _seq_issues(nums: list[int], label: str) -> None:
        if not nums:
            return
        expected = list(range(1, max(nums) + 1))
        missing = [n for n in expected if n not in nums]
        dup = sorted({n for n in nums if nums.count(n) > 1})
        if missing or dup or nums != sorted(nums):
            out.append(
                _finding(
                    severity="warn",
                    category="captions",
                    message=f"手打{label}編號可能不連貫（僅列出，不自動重編）。",
                    current=f"出現={nums[:20]} 缺={missing} 重複={dup}",
                    expected="由 1 起連續編號",
                    autofixable=False,
                    rule_id=f"caption-{label}",
                )
            )
    _seq_issues(fig_nums, "圖")
    _seq_issues(tbl_nums, "表")
    if caption_issues:
        out.append(
            _finding(
                severity="info",
                category="captions",
                message="部分圖表標題編號不是阿拉伯數字，請人工確認。",
                current="; ".join(x[1] for x in caption_issues[:5]),
                autofixable=False,
                paragraph=caption_issues[0][0],
                rule_id="caption-format",
            )
        )
    if cites:
        missing = [n for n in range(1, max(cites) + 1) if n not in cites]
        if missing:
            out.append(
                _finding(
                    severity="info",
                    category="citations",
                    message="正文引用編號可能不連貫（僅列出，不自動改）。",
                    current=f"缺 {missing[:20]}",
                    autofixable=False,
                    rule_id="cite-seq",
                )
            )
    return out


def _caption_continuity_findings(diagnostics: dict[str, Any], outline) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    issues = ((diagnostics or {}).get("captions") or {}).get("issues") or []
    for issue in issues:
        paragraph = issue.get("paragraph")
        out.append(
            _finding(
                severity="warn",
                category="captions",
                message=str(issue.get("message") or "圖表編號不連續，請人工核對。"),
                current=str(issue.get("found") or ""),
                expected=str(issue.get("expected") or ""),
                autofixable=False,
                paragraph=paragraph if isinstance(paragraph, int) else None,
                chapter=chapter_for_paragraph(outline, paragraph or 0) if isinstance(paragraph, int) else None,
                rule_id="caption.numbering_continuity",
            )
        )
    return out
