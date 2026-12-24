from __future__ import annotations

import re
from typing import Any

CATEGORY_LABELS = {
    "page": "頁面與邊界",
    "fonts": "字型",
    "font": "字型",
    "styles": "樣式",
    "headings": "標題",
    "heading": "標題",
    "body": "內文",
    "punct": "標點與空白",
    "paragraph": "段落",
    "sections": "分節與頁碼",
    "fields": "目錄與頁碼欄位",
    "captions": "圖表標題",
    "citations": "文獻引用",
    "preserve": "表格、圖片與公式",
}

SEVERITY_LABELS = {
    "error": "錯誤",
    "warn": "警告",
    "info": "提醒",
}

_PAGE_FMT = {
    "lowerRoman": "小寫羅馬數字（i、ii、iii）",
    "upperRoman": "大寫羅馬數字（I、II、III）",
    "decimal": "阿拉伯數字（1、2、3）",
    None: "尚未指定",
    "None": "尚未指定",
}

_ENGINEER_RE = re.compile(
    r"eastAsia=|ascii=|theme=|line=|rule=auto|size=|bold=|front=|body=|twips|sectPr|styles\.xml|rFonts|\*Theme",
    re.I,
)


def category_label(category: str | None) -> str:
    key = str(category or "")
    return CATEGORY_LABELS.get(key, "其他")


def severity_label(severity: str | None) -> str:
    return SEVERITY_LABELS.get(str(severity or ""), "提醒")


def location_label(location: dict[str, Any] | None) -> str:
    loc = location or {}
    paragraph = loc.get("paragraph")
    section = loc.get("section")
    chapter = str(loc.get("chapter") or "").strip()
    parts: list[str] = []
    if isinstance(paragraph, int):
        parts.append(f"第 {paragraph + 1} 段")
    if isinstance(section, int):
        parts.append(f"第 {section + 1} 節")
    if chapter:
        parts.append(chapter)
    return " · ".join(parts) if parts else "整份文件"


def _parse_east_ascii(value: str | None) -> tuple[str | None, str | None]:
    text = str(value or "")
    east = None
    ascii_font = None
    m_east = re.search(r"eastAsia=([^,]*)", text)
    m_ascii = re.search(r"ascii=([^,]*)", text)
    if m_east:
        east = m_east.group(1).strip()
        if east in {"None", ""}:
            east = None
    if m_ascii:
        ascii_font = m_ascii.group(1).strip()
        if ascii_font in {"None", ""}:
            ascii_font = None
    if east is None and ascii_font is None and " / " in text:
        left, right = text.split(" / ", 1)
        east, ascii_font = left.strip() or None, right.strip() or None
    return east, ascii_font


def _plain_font(value: str | None, fallback: str) -> str:
    text = (value or "").strip()
    if not text or text in {"None", "未設定"}:
        return fallback
    return text


def _pt_number(value: str | None) -> str | None:
    text = str(value or "")
    match = re.search(r"(\d+(?:\.\d+)?)\s*pt", text, re.I)
    if match:
        number = match.group(1)
        if number.endswith(".0"):
            number = number[:-2]
        return number
    match = re.search(r"size=(\d+(?:\.\d+)?)", text)
    if match:
        number = match.group(1)
        if number.endswith(".0"):
            number = number[:-2]
        return number
    return None


def _mm_text(value: str | None) -> str:
    text = str(value or "").strip()
    if not text or text == "未設定":
        return "尚未設定"
    return text.replace(" mm", " 公釐")


def _line_spacing_plain(current: str | None, expected: str | None) -> tuple[str, str]:
    expected_text = str(expected or "")
    current_text = str(current or "")
    expected_mult = None
    match = re.search(r"（\s*([0-9.]+)\s*倍）", expected_text)
    if match:
        expected_mult = match.group(1)
    elif "倍" in expected_text:
        expected_mult = expected_text
    current_plain = "目前的行距與學校規定不同"
    line_match = re.search(r"line=(\d+|None)", current_text)
    if line_match and line_match.group(1) not in {"None", ""}:
        try:
            raw = int(line_match.group(1))
            multiple = raw / 240
            current_plain = f"目前大約是 {multiple:g} 倍行高"
        except ValueError:
            current_plain = "目前的行距與學校規定不同"
    elif current_text:
        current_plain = current_text if "倍" in current_text else "目前的行距與學校規定不同"
    expected_plain = f"{expected_mult} 倍行高" if expected_mult else (expected_text or "學校規定的行距")
    return current_plain, expected_plain


def _heading_level(rule_id: str) -> str:
    match = re.search(r"(\d+)$", rule_id or "")
    return match.group(1) if match else ""


def _page_fmt(value: str | None) -> str:
    key = None if value in {None, "", "None"} else str(value)
    return _PAGE_FMT.get(key, str(value))


def _student_copy(finding: dict[str, Any]) -> dict[str, str]:
    rule_id = str(finding.get("rule_id") or "")
    current = finding.get("current")
    expected = finding.get("expected")
    original = str(finding.get("message") or "")
    location = location_label(finding.get("location") if isinstance(finding.get("location"), dict) else {})
    where = "" if location == "整份文件" else f"{location}："

    if rule_id == "page-missing-sect":
        return {
            "message": "這份文件缺少頁面設定，系統無法確認紙張大小與邊界。",
            "how_to_fix": "用 Word 開啟後，到「版面配置 → 紙張大小」選 A4，再到「邊界」依學校規定設定上下左右。",
            "display_current": "找不到頁面設定",
            "display_expected": "A4 紙張，並依學校規定設定邊界",
        }
    if rule_id == "page-size":
        return {
            "message": f"{where}紙張不是 A4。學校規定使用 A4。",
            "how_to_fix": "到 Word「版面配置 → 紙張大小」改成 A4。",
            "display_current": "目前不是 A4",
            "display_expected": "A4",
        }
    if rule_id.startswith("margin-"):
        side = {"margin-top": "上", "margin-bottom": "下", "margin-left": "左", "margin-right": "右"}.get(rule_id, "")
        current_plain = _mm_text(current if isinstance(current, str) else None)
        expected_plain = _mm_text(expected if isinstance(expected, str) else None)
        section_no = ""
        loc = finding.get("location") if isinstance(finding.get("location"), dict) else {}
        if isinstance(loc.get("section"), int):
            section_no = f"第 {loc['section'] + 1} 節"
        return {
            "message": f"{section_no}{side}邊界是 {current_plain}，學校規定 {expected_plain}。",
            "how_to_fix": f"到 Word「版面配置 → 邊界 → 自訂邊界」，把{side}邊界改成 {expected_plain}。",
            "display_current": current_plain,
            "display_expected": expected_plain,
        }
    if rule_id == "styles-missing":
        return {
            "message": "這份文件缺少樣式設定，系統改為直接檢查文字格式。",
            "how_to_fix": "用 Word 開啟後，到「常用 → 樣式」確認內文與標題都有套用樣式，再依學校規定調整字型與字級。",
            "display_current": "缺少樣式設定",
            "display_expected": "內文與標題都套用正確樣式",
        }
    if rule_id in {"docdefaults-fonts", "run-fonts"}:
        east, ascii_font = _parse_east_ascii(expected if isinstance(expected, str) else None)
        east = _plain_font(east, "學校規定的中文字型")
        ascii_font = _plain_font(ascii_font, "學校規定的英文字型")
        current_east, current_ascii = _parse_east_ascii(current if isinstance(current, str) else None)
        if rule_id == "docdefaults-fonts":
            current_plain = "預設字型尚未分開設定中文與英文"
            if current_east or current_ascii:
                current_plain = f"中文目前是 {_plain_font(current_east, '未指定')}，英文目前是 {_plain_font(current_ascii, '未指定')}"
            message = f"整份文件的預設字型還沒分開設定：中文應為 {east}，英文應為 {ascii_font}。"
        else:
            current_plain = str(current or "部分內文字型與規定不同")
            if _ENGINEER_RE.search(current_plain):
                current_plain = "部分內文字型與規定不同"
            message = f"{where}內文字型與學校規定不同。中文應使用 {east}，英文應使用 {ascii_font}。"
        return {
            "message": message,
            "how_to_fix": f"全選內文 → 常用 → 字型：中文選 {east}、英文選 {ascii_font}。也可到「常用 → 樣式」修改內文樣式後再套用。",
            "display_current": current_plain,
            "display_expected": f"中文 {east}、英文 {ascii_font}",
        }
    if rule_id in {"docdefaults-size", "run-size"}:
        current_pt = _pt_number(current if isinstance(current, str) else None)
        expected_pt = _pt_number(expected if isinstance(expected, str) else None) or "12"
        if rule_id == "docdefaults-size":
            current_plain = f"{current_pt} pt" if current_pt else "尚未設定"
            message = f"文件預設的內文字型大小是 {current_plain}，學校規定 {expected_pt} pt。"
        else:
            current_plain = str(current or "部分內文字級不符")
            message = f"{where}內文字型大小與學校規定不同，學校規定 {expected_pt} pt。"
            if current_pt:
                message = f"{where}內文字型大小是 {current_pt} pt，學校規定 {expected_pt} pt。"
                current_plain = f"{current_pt} pt"
        return {
            "message": message,
            "how_to_fix": f"全選內文 → 常用 → 字型大小改成 {expected_pt}。",
            "display_current": current_plain,
            "display_expected": f"{expected_pt} pt",
        }
    if rule_id in {"docdefaults-spacing", "para-spacing"}:
        current_plain, expected_plain = _line_spacing_plain(
            current if isinstance(current, str) else None,
            expected if isinstance(expected, str) else None,
        )
        if rule_id == "para-spacing":
            current_plain = str(current or "部分段落")
            expected_plain = str(expected or "學校規定的行距")
            message = f"部分內文段落的行距與學校規定不同，學校規定 {expected_plain}。"
        else:
            message = f"文件預設行距不符合學校規定。{current_plain}，學校規定 {expected_plain}。"
        return {
            "message": message,
            "how_to_fix": f"全選內文 → 常用 → 段落 → 行距，改成 {expected_plain}。",
            "display_current": current_plain,
            "display_expected": expected_plain,
        }
    if rule_id.startswith("heading-style-"):
        level = _heading_level(rule_id)
        expected_pt = _pt_number(expected if isinstance(expected, str) else None) or ""
        current_pt = _pt_number(current if isinstance(current, str) else None)
        bold_needed = "bold=True" in str(expected or "") or "粗體" in str(expected or "")
        size_text = f"{expected_pt} pt" if expected_pt else "學校規定的字級"
        current_plain = f"{current_pt} pt" if current_pt else "字級或粗體與規定不同"
        bold_text = "，並使用粗體" if bold_needed else ""
        return {
            "message": f"第 {level} 層標題的樣式不符合學校規定，應為 {size_text}{bold_text}。",
            "how_to_fix": f"到 Word「常用 → 樣式」，修改「標題 {level}」：字型大小改成 {expected_pt or '規定字級'}{bold_text}，再重新套用到各章標題。",
            "display_current": current_plain,
            "display_expected": f"{size_text}{bold_text}",
        }
    if rule_id.startswith("heading-run-size-"):
        level = _heading_level(rule_id)
        current_pt = _pt_number(current if isinstance(current, str) else None) or "目前字級"
        expected_pt = _pt_number(expected if isinstance(expected, str) else None) or "規定字級"
        snippet = original.split("：", 1)[-1] if "：" in original else ""
        title_bit = f"「{snippet}」" if snippet and snippet != original else ""
        return {
            "message": f"{where}第 {level} 層標題{title_bit}字型大小是 {current_pt} pt，學校規定 {expected_pt} pt。",
            "how_to_fix": f"點選該標題 → 常用 → 字型大小改成 {expected_pt}，或重新套用「標題 {level}」樣式。",
            "display_current": f"{current_pt} pt",
            "display_expected": f"{expected_pt} pt",
        }
    if rule_id.startswith("heading-run-bold-"):
        level = _heading_level(rule_id)
        snippet = original.split("：", 1)[-1] if "：" in original else ""
        title_bit = f"「{snippet}」" if snippet and snippet != original else ""
        return {
            "message": f"{where}第 {level} 層標題{title_bit}沒有使用粗體，學校規定標題要加粗。",
            "how_to_fix": "點選該標題 → 常用 → 按下粗體 B。",
            "display_current": "沒有粗體",
            "display_expected": "粗體",
        }
    if rule_id == "punct-fullwidth":
        return {
            "message": f"{where}中文句子裡出現半形逗號或句號，建議改成全形標點。",
            "how_to_fix": "在 Word 用「常用 → 取代」，把中文句子裡的半形逗號、句號改成全形。數字、英文與網址請不要一起改。",
            "display_current": str(current or "部分段落使用半形標點"),
            "display_expected": "中文全形標點",
        }
    if rule_id == "punct-double-space":
        return {
            "message": f"{where}中文字之間出現連續空白，建議刪成沒有多餘空格。",
            "how_to_fix": "在 Word 搜尋兩個以上的空白，把中文字之間多餘的空格刪掉。",
            "display_current": str(current or "部分段落有連續空白"),
            "display_expected": "中文字之間不要插入多餘空白",
        }
    if rule_id in {"fields-punct-update-hint", "fields-update-hint", "fields-present"}:
        return {
            "message": original if "F9" in original else "下載後請在 Word 開啟檔案，全選後按 F9，更新目錄、頁碼與圖表編號。",
            "how_to_fix": "用 Word 開啟檔案 → 全選 Ctrl+A → 按 F9 → 若出現對話框，選擇「更新整個目錄」。",
            "display_current": "目錄、頁碼或圖表編號可能尚未更新",
            "display_expected": "在 Word 更新功能變數後再繳交",
        }
    if rule_id == "sections-count":
        return {
            "message": "文件已有正文，但分節不足。前言頁碼通常用羅馬數字，正文用阿拉伯數字。",
            "how_to_fix": "把游標放到正文第一章前面 → 版面配置 → 分隔設定 → 分節符號（下一頁）。接著分別設定前言與正文的頁碼格式。",
            "display_current": str(current or "分節不足"),
            "display_expected": str(expected or "至少分成前言與正文兩節"),
        }
    if rule_id == "sections-pgnum":
        front = None
        body = None
        current_text = str(current or "")
        expected_text = str(expected or "")
        m_front = re.search(r"front=([^,]*)", current_text)
        m_body = re.search(r"body=([^,]*)", current_text)
        e_front = re.search(r"front=([^,]*)", expected_text)
        e_body = re.search(r"body=([^,]*)", expected_text)
        front = m_front.group(1).strip() if m_front else None
        body = m_body.group(1).strip() if m_body else None
        exp_front = e_front.group(1).strip() if e_front else "lowerRoman"
        exp_body = e_body.group(1).strip() if e_body else "decimal"
        return {
            "message": (
                f"頁碼格式與學校規定不完全相符。前言目前是 {_page_fmt(front)}，"
                f"正文目前是 {_page_fmt(body)}；學校規定前言用 {_page_fmt(exp_front)}、正文用 {_page_fmt(exp_body)}。"
            ),
            "how_to_fix": "雙擊頁尾，取消「連結到前一節」。再到「插入 → 頁碼 → 頁碼格式」，前言改成羅馬數字，正文改成阿拉伯數字。",
            "display_current": f"前言 {_page_fmt(front)}、正文 {_page_fmt(body)}",
            "display_expected": f"前言 {_page_fmt(exp_front)}、正文 {_page_fmt(exp_body)}",
        }
    if rule_id == "preserve-table":
        return {
            "message": "文件裡有較複雜的表格。自動修復時會原樣保留，請自行核對框線與合併儲存格。",
            "how_to_fix": "點選表格，用「表格設計／版面配置」檢查欄寬、列高與跨頁是否斷裂。",
            "display_current": f"偵測到 {current} 個複雜表格" if current else "偵測到複雜表格",
            "display_expected": "修復後仍保持原表格內容",
        }
    if rule_id == "preserve-image":
        return {
            "message": "文件裡有圖片。自動修復時會原樣保留，請自行確認位置與圖說。",
            "how_to_fix": "點選圖片，到「圖片格式 → 文繞圖」調整位置，並確認圖說緊接在圖片下方。",
            "display_current": "偵測到圖片",
            "display_expected": "修復後仍保持原圖片",
        }
    if rule_id == "preserve-math":
        return {
            "message": "文件裡有方程式。自動修復時會原樣保留，請自行確認顯示是否正常。",
            "how_to_fix": "在 Word 中雙擊方程式確認內容。若變成亂碼，改用「插入 → 方程式」重新輸入。",
            "display_current": "偵測到方程式",
            "display_expected": "修復後仍保持原方程式",
        }
    if rule_id == "preserve-textbox":
        return {
            "message": "文件裡有文字方塊。自動修復時會原樣保留，請自行確認有沒有被版面擠壓。",
            "how_to_fix": "點選文字方塊，調整位置與文繞圖。若內容應屬正文，可貼回一般段落。",
            "display_current": "偵測到文字方塊",
            "display_expected": "修復後仍保持原文字方塊",
        }
    if rule_id in {"caption-圖", "caption-表"}:
        kind = "圖" if rule_id.endswith("圖") else "表"
        return {
            "message": f"{kind}標題編號可能不連貫，例如跳號或重複。系統只列出問題，不會自動重編。",
            "how_to_fix": f"依出現順序核對「{kind} 1」「{kind} 2」是否從 1 開始連續。建議改用 Word「參考資料 → 插入標號」。",
            "display_current": "編號可能跳號或重複",
            "display_expected": "由 1 起連續編號",
        }
    if rule_id == "caption-format":
        return {
            "message": f"{where}部分圖表標題不是用阿拉伯數字編號，請人工確認。",
            "how_to_fix": "把「圖一」「表一」這類寫法改成「圖 1」「表 1」，並依出現順序連續編號。",
            "display_current": str(current or "編號格式需確認"),
            "display_expected": "使用阿拉伯數字編號",
        }
    if rule_id == "caption.numbering_continuity":
        plain = original if original and not _ENGINEER_RE.search(original) else "圖表編號不連續，請人工核對。"
        return {
            "message": f"{where}{plain}",
            "how_to_fix": "依出現順序核對圖表編號是否從 1 開始、沒有跳號或重複，必要時改用 Word 插入標號。",
            "display_current": str(current or "編號不連續"),
            "display_expected": str(expected or "連續編號"),
        }
    if rule_id == "cite-seq":
        return {
            "message": "正文引用編號可能不連貫，例如缺少某個號碼。系統只列出問題，不會自動改編號。",
            "how_to_fix": "用尋找檢查正文 [1]、[2] 是否從 1 起連續，並對照參考文獻清單補上缺號或改正錯號。",
            "display_current": str(current or "引用編號可能缺號").replace("缺 ", "缺少 "),
            "display_expected": "由 1 起連續編號",
        }

    fallback_message = original if original and not _ENGINEER_RE.search(original) else "這項格式與學校規定不同，請依下方步驟在 Word 中修改。"
    current_plain = "" if current is None else str(current)
    expected_plain = "" if expected is None else str(expected)
    if _ENGINEER_RE.search(current_plain):
        current_plain = "目前格式與規定不同"
    if _ENGINEER_RE.search(expected_plain):
        expected_plain = "學校規定的格式"
    return {
        "message": f"{where}{fallback_message}",
        "how_to_fix": "用 Microsoft Word 開啟檔案，依學校規定修改這項格式後再存檔。",
        "display_current": current_plain or "與規定不同",
        "display_expected": expected_plain or "學校規定的格式",
    }


def decorate_finding(finding: dict[str, Any]) -> dict[str, Any]:
    decorated = dict(finding)
    copy = _student_copy(finding)
    location = finding.get("location") if isinstance(finding.get("location"), dict) else {}
    decorated["technical_message"] = finding.get("message")
    decorated["technical_current"] = finding.get("current")
    decorated["technical_expected"] = finding.get("expected")
    decorated["message"] = copy["message"]
    decorated["student_message"] = copy["message"]
    decorated["how_to_fix"] = copy["how_to_fix"]
    decorated["display_current"] = copy["display_current"]
    decorated["display_expected"] = copy["display_expected"]
    decorated["category_label"] = category_label(finding.get("category"))
    decorated["severity_label"] = severity_label(finding.get("severity"))
    decorated["location_label"] = location_label(location)
    return decorated


def decorate_findings(findings: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    return [decorate_finding(item) for item in (findings or [])]
