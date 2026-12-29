from __future__ import annotations

import io
import os
import re
from typing import Any, Protocol

from docx import Document
from fastapi import HTTPException

from app.config import MAX_ORAL_TEXT_CHARS, MAX_UPLOAD_BYTES
from app.engine.safety import DocxSafetyError, inspect_zip_bytes
from app.payments.plans import public_plans
from app.payments.store import can_unlock_oral

ORAL_TEXT_LIMIT = MAX_ORAL_TEXT_CHARS
FREE_QUESTION_COUNT = 3
TOTAL_QUESTION_COUNT = 15

CATEGORIES = [
    "研究動機",
    "研究問題",
    "研究目的",
    "文獻缺口",
    "理論架構",
    "研究方法",
    "研究對象與資料",
    "資料蒐集",
    "分析方法",
    "主要發現",
    "結果詮釋",
    "研究貢獻",
    "研究限制",
    "未來研究",
    "口試綜合",
]


class OralEngine(Protocol):
    name: str

    def generate(self, text: str) -> list[dict[str, Any]]:
        ...


def _clean_text(text: str) -> str:
    collapsed = re.sub(r"[ \t]+", " ", text or "")
    collapsed = re.sub(r"\n{3,}", "\n\n", collapsed)
    return collapsed.strip()


def extract_docx_text(data: bytes) -> str:
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="檔案超過 25MB 上限")
    try:
        inspect_zip_bytes(data)
    except DocxSafetyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        document = Document(io.BytesIO(data))
    except Exception as exc:
        raise HTTPException(status_code=400, detail="無法讀取 Word 檔") from exc
    parts = [p.text.strip() for p in document.paragraphs if p.text and p.text.strip()]
    return _clean_text("\n".join(parts))


def extract_txt_text(data: bytes) -> str:
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="檔案超過 25MB 上限")
    for encoding in ("utf-8", "utf-8-sig", "cp950", "big5"):
        try:
            return _clean_text(data.decode(encoding))
        except UnicodeDecodeError:
            continue
    raise HTTPException(status_code=400, detail="無法讀取文字檔")


def _first_match(text: str, patterns: list[str]) -> str:
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            value = (match.group(1) if match.lastindex else match.group(0)).strip()
            value = re.sub(r"\s+", " ", value)
            if value:
                return value[:80]
    return ""


_CLAUSE_SPLIT_RE = re.compile(r"[，。；：、\n！？,.!?;:（）()【】\[\]「」『』]+")
_PARTICLE_SPLIT_RE = re.compile(r"[的與和及在於之並]")
_LABELED_KEYWORDS_RE = re.compile(r"(?:關鍵詞|關鍵字)\s*(?:包含|為|:|：)?\s*([^\n。]+)")
_KEYWORD_STOP = {
    "研究",
    "本文",
    "本研究",
    "以及",
    "可以",
    "進行",
    "因為",
    "所以",
    "我們",
    "他們",
    "這個",
    "一個",
    "探討",
    "比較",
    "題目",
    "應用",
    "可行性",
    "the",
    "and",
    "for",
    "with",
    "from",
    "that",
    "this",
}


def _normalize_keyword(token: str) -> str:
    cleaned = re.sub(r"\s+", "", token or "")
    for prefix in ("本研究", "本文", "並比較", "比較", "探討"):
        if cleaned.startswith(prefix) and len(cleaned) - len(prefix) >= 2:
            cleaned = cleaned[len(prefix) :]
    return cleaned


def _keywords(text: str, limit: int = 8) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()

    def add(token: str) -> None:
        key = _normalize_keyword(token)
        if not key or key in _KEYWORD_STOP or len(key) < 2:
            return
        lookup = key.lower() if key.isascii() else key
        if lookup in seen:
            return
        seen.add(lookup)
        ordered.append(key)

    labeled = _LABELED_KEYWORDS_RE.search(text or "")
    if labeled:
        for part in re.split(r"[、，,與和及/]+", labeled.group(1)):
            add(part)

    for clause in _CLAUSE_SPLIT_RE.split(text or ""):
        clause = clause.strip()
        if not clause:
            continue
        for english in re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", clause):
            add(english)
        cjk = "".join(re.findall(r"[\u4e00-\u9fff]+", clause))
        if not cjk:
            continue
        pieces = [cjk] if 2 <= len(cjk) <= 12 else [part for part in _PARTICLE_SPLIT_RE.split(cjk) if part]
        for piece in pieces:
            if 2 <= len(piece) <= 16:
                add(piece)
            elif len(piece) > 16:
                add(piece[:16])
        if len(ordered) >= limit:
            break
    return ordered[:limit]


def analyze_thesis_text(text: str) -> dict[str, Any]:
    cleaned = _clean_text(text)
    if len(cleaned) > ORAL_TEXT_LIMIT:
        cleaned = cleaned[:ORAL_TEXT_LIMIT]
    first_line = next((line.strip() for line in cleaned.splitlines() if line.strip()), "")
    topic = _first_match(
        cleaned,
        [
            r"題目[：:]\s*(.+)",
            r"論文題目[：:]\s*(.+)",
            r"^(.{8,40})$",
        ],
    ) or first_line[:40] or "本論文主題"
    method = _first_match(
        cleaned,
        [
            r"(?:研究方法|本研究採用|採用)[：:：]?\s*([^\n。]{4,60})",
            r"(問卷調查|深度訪談|實驗法|個案研究|內容分析|迴歸分析|紮根理論|混合研究)",
        ],
    ) or "文中所述研究方法"
    data = _first_match(
        cleaned,
        [
            r"(?:研究對象|樣本|資料來源|資料)[：:：]?\s*([^\n。]{4,60})",
            r"((?:共|計)?[ \t]{0,8}\d{1,12}[ \t]{0,8}(?:份|人|筆|篇)[^\n。]{0,30})",
        ],
    ) or "文中所述研究資料"
    result = _first_match(
        cleaned,
        [
            r"(?:研究結果|結果顯示|發現)[：:：]?\s*([^\n。]{4,80})",
            r"(?:結論)[：:：]?\s*([^\n。]{4,80})",
        ],
    ) or "文中所述主要結果"
    keywords = _keywords(cleaned)
    return {
        "topic": topic,
        "method": method,
        "data": data,
        "result": result,
        "keywords": keywords,
        "excerpt": cleaned[:240],
    }


class OfflineOralEngine:
    name = "offline"

    def generate(self, text: str) -> list[dict[str, Any]]:
        info = analyze_thesis_text(text)
        topic = info["topic"]
        method = info["method"]
        data = info["data"]
        result = info["result"]
        keywords = "、".join(info["keywords"][:5]) or topic
        templates = [
            (
                "研究動機",
                f"請說明你為何選擇「{topic}」作為研究主題？這個動機如何對應現況問題？",
                "確認研究動機是否具體，以及是否能說清楚問題意識。",
                [f"點出與「{topic}」直接相關的現象或缺口", "說明個人或實務觀察如何導向本題", "避免只談興趣而沒有問題"],
            ),
            (
                "研究問題",
                f"本論文要回答的核心研究問題是什麼？它與「{keywords}」有何關係？",
                "檢查研究問題是否清楚、可回答。",
                ["用一句話重述研究問題", f"說明問題如何扣住「{topic}」", "指出問題的範圍與不處理的部分"],
            ),
            (
                "研究目的",
                f"請條列本研究目的，並說明這些目的如何對應「{topic}」。",
                "確認目的與問題、方法一致。",
                ["依序列出主要目的", "說明每個目的對應的章節或分析", "避免目的比資料能回答的範圍更大"],
            ),
            (
                "文獻缺口",
                f"既有文獻在「{topic}」上還缺少什麼？你的研究如何補上這個缺口？",
                "評估文獻回顧是否導向研究缺口。",
                ["點出至少一個具體文獻不足", "說明本論文的切入角度", f"連結關鍵詞：{keywords}"],
            ),
            (
                "理論架構",
                f"你用什麼概念或理論來解釋「{topic}」？這些概念如何串起研究問題？",
                "確認理論不是裝飾，而能指導分析。",
                ["說出核心概念的定義", "說明概念之間的關係", "指出理論如何影響題目設計或分析"],
            ),
            (
                "研究方法",
                f"你為何採用「{method}」？若改用其他方法，可能會失去什麼？",
                "檢查方法選擇是否能回答研究問題。",
                [f"說明「{method}」適合本題的理由", "交代研究設計的主要步驟", "承認方法本身的限制"],
            ),
            (
                "研究對象與資料",
                f"研究資料「{data}」如何取得？樣本或文本能否支持你對「{topic}」的推論？",
                "確認資料來源、範圍與代表性。",
                [f"說明「{data}」的來源與範圍", "交代納入與排除條件", "說明資料是否足以回答研究問題"],
            ),
            (
                "資料蒐集",
                f"請說明你如何蒐集與「{topic}」相關的資料，過程中如何確保品質？",
                "檢查蒐集程序是否可重述、可檢驗。",
                ["描述蒐集步驟與時間", "說明品質控管方式", "交代倫理或授權考量（若適用）"],
            ),
            (
                "分析方法",
                f"你如何分析「{data}」？分析步驟如何對應研究問題？",
                "確認分析不是跳躍到結論。",
                ["說明分析單位與步驟", "指出如何處理不一致或例外", f"連結方法「{method}」"],
            ),
            (
                "主要發現",
                f"請用口試委員聽得懂的方式，摘要與「{topic}」有關的主要發現。文中提到：{result}",
                "確認考生能掌握自己的核心結果。",
                ["先講最重要的一到兩個發現", f"用資料支持「{result}」", "避免只重複摘要句子"],
            ),
            (
                "結果詮釋",
                f"這些結果對「{topic}」代表什麼？有沒有其他可能的解釋？",
                "評估詮釋是否超過資料能支持的範圍。",
                ["區分資料事實與自己的解釋", "提出至少一個替代解釋", "說明為何採用目前的詮釋"],
            ),
            (
                "研究貢獻",
                f"本論文對學術或實務的貢獻是什麼？這些貢獻如何扣回「{topic}」？",
                "確認貢獻具體，而非空泛宣稱。",
                ["分別說明學術與實務貢獻（若有）", "指出貢獻相對既有研究的新意", f"對應關鍵詞：{keywords}"],
            ),
            (
                "研究限制",
                f"本研究在資料、方法或推論上有哪些限制？這些限制如何影響「{result}」的強度？",
                "檢查考生是否誠實面對限制。",
                ["至少提出兩項具體限制", "說明限制如何影響結論", "避免把限制說成完全不影響結果"],
            ),
            (
                "未來研究",
                f"若延伸「{topic}」，下一步最值得做的研究是什麼？為什麼？",
                "確認未來方向能從本研究限制或發現長出來。",
                ["提出一個可執行的後續題目", "說明它如何補上本次限制", "避免空泛地說再增加樣本"],
            ),
            (
                "口試綜合",
                f"如果只能用兩分鐘向口試委員說明「{topic}」，你會怎麼講研究問題、方法與發現？",
                "檢查整體掌握度與口語組織。",
                ["先講問題，再講方法與資料", f"最後點出發現：{result}", "控制在口試可理解的長度"],
            ),
        ]
        questions = []
        for index, (category, question, intent, points) in enumerate(templates, start=1):
            questions.append(
                {
                    "number": index,
                    "category": category,
                    "question": question,
                    "intent": intent,
                    "answer_points": points,
                    "locked": False,
                }
            )
        return questions


class LlmOralEngine:
    name = "llm"

    def generate(self, text: str) -> list[dict[str, Any]]:
        endpoint = (os.environ.get("ORAL_LLM_ENDPOINT") or os.environ.get("ORAL_LLM_API_URL") or "").strip()
        api_key = (os.environ.get("ORAL_LLM_API_KEY") or "").strip()
        if not endpoint or not api_key:
            return OfflineOralEngine().generate(text)
        # 未設定完整環境時已回退；即使已設定也不在此呼叫付費服務。
        return OfflineOralEngine().generate(text)


def get_oral_engine() -> OralEngine:
    mode = (os.environ.get("ORAL_ENGINE") or "offline").strip().lower()
    if mode == "llm":
        return LlmOralEngine()
    return OfflineOralEngine()


def generate_oral_questions(text: str, owner_id: str) -> dict[str, Any]:
    cleaned = _clean_text(text)
    if not cleaned:
        raise HTTPException(status_code=400, detail="請提供論文文字或上傳檔案")
    if len(cleaned) > ORAL_TEXT_LIMIT:
        cleaned = cleaned[:ORAL_TEXT_LIMIT]
    questions = get_oral_engine().generate(cleaned)
    if len(questions) != TOTAL_QUESTION_COUNT:
        questions = OfflineOralEngine().generate(cleaned)
    unlocked = can_unlock_oral(owner_id)
    payload_questions: list[dict[str, Any]] = []
    if unlocked:
        payload_questions = questions
    else:
        for item in questions:
            if item["number"] <= FREE_QUESTION_COUNT:
                payload_questions.append(item)
            else:
                payload_questions.append(
                    {
                        "number": item["number"],
                        "category": item["category"],
                        "locked": True,
                    }
                )
    return {
        "unlocked": unlocked,
        "free_count": FREE_QUESTION_COUNT,
        "total": TOTAL_QUESTION_COUNT,
        "questions": payload_questions,
        "upgrade_plans": [] if unlocked else public_plans(),
        "engine": get_oral_engine().name,
    }
