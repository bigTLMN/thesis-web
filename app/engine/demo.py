from __future__ import annotations

import io

from docx import Document
from docx.enum.text import WD_LINE_SPACING
from docx.oxml.ns import qn
from docx.shared import Mm, Pt
from lxml import etree

DEMO_FILENAME = "示範碩士論文_深度學習光學檢測.docx"
DEMO_TITLE = "深度學習於智慧製造光學檢測之應用研究（示範論文）"
DEMO_HYPERLINK_URL = "https://example.org"
_REL_HYPERLINK = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_WRONG_EAST_ASIA = "微軟正黑體"
_WRONG_ASCII = "Arial"
_WRONG_SIZE_PT = 11


def _set_run_font(run, east_asia: str, ascii_font: str, size_pt: float) -> None:
    run.font.size = Pt(size_pt)
    run.font.name = ascii_font
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = etree.SubElement(rpr, qn("w:rFonts"))
    rfonts.set(qn("w:eastAsia"), east_asia)
    rfonts.set(qn("w:ascii"), ascii_font)
    rfonts.set(qn("w:hAnsi"), ascii_font)
    rfonts.set(qn("w:cs"), ascii_font)


def _apply_wrong_body_format(paragraph) -> None:
    paragraph.paragraph_format.line_spacing_rule = WD_LINE_SPACING.SINGLE
    paragraph.paragraph_format.line_spacing = 1.0
    for run in paragraph.runs:
        _set_run_font(run, _WRONG_EAST_ASIA, _WRONG_ASCII, _WRONG_SIZE_PT)


def _add_body(doc: Document, text: str):
    paragraph = doc.add_paragraph()
    run = paragraph.add_run(text)
    _set_run_font(run, _WRONG_EAST_ASIA, _WRONG_ASCII, _WRONG_SIZE_PT)
    paragraph.paragraph_format.line_spacing_rule = WD_LINE_SPACING.SINGLE
    paragraph.paragraph_format.line_spacing = 1.0
    return paragraph


def _add_heading(doc: Document, text: str, level: int):
    heading = doc.add_heading(text, level=level)
    size = 16 if level == 1 else 13
    _apply_wrong_body_format(heading)
    for run in heading.runs:
        _set_run_font(run, _WRONG_EAST_ASIA, _WRONG_ASCII, size)
        run.bold = True
    return heading


def _add_hyperlink(paragraph, url: str, text: str) -> None:
    rel_id = paragraph.part.relate_to(url, _REL_HYPERLINK, is_external=True)
    hyperlink = etree.SubElement(paragraph._p, qn("w:hyperlink"))
    hyperlink.set(f"{{{_R_NS}}}id", rel_id)
    run = etree.SubElement(hyperlink, qn("w:r"))
    rpr = etree.SubElement(run, qn("w:rPr"))
    rfonts = etree.SubElement(rpr, qn("w:rFonts"))
    rfonts.set(qn("w:eastAsia"), _WRONG_EAST_ASIA)
    rfonts.set(qn("w:ascii"), _WRONG_ASCII)
    rfonts.set(qn("w:hAnsi"), _WRONG_ASCII)
    sz = etree.SubElement(rpr, qn("w:sz"))
    sz.set(qn("w:val"), str(int(_WRONG_SIZE_PT * 2)))
    sz_cs = etree.SubElement(rpr, qn("w:szCs"))
    sz_cs.set(qn("w:val"), str(int(_WRONG_SIZE_PT * 2)))
    text_el = etree.SubElement(run, qn("w:t"))
    text_el.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    text_el.text = text


def build_demo_thesis_bytes() -> bytes:
    """Return an in-memory Taiwan Master's thesis .docx with intentional format issues."""
    doc = Document()
    for section in doc.sections:
        section.page_width = Mm(210)
        section.page_height = Mm(297)
        section.top_margin = Mm(20)
        section.bottom_margin = Mm(20)
        section.left_margin = Mm(20)
        section.right_margin = Mm(20)

    title = doc.add_paragraph()
    title_run = title.add_run(DEMO_TITLE)
    _set_run_font(title_run, _WRONG_EAST_ASIA, _WRONG_ASCII, 16)
    title.paragraph_format.line_spacing_rule = WD_LINE_SPACING.SINGLE

    _add_heading(doc, "第一章 緒論", 1)
    _add_body(
        doc,
        "本章說明研究動機、問題定義與論文章節安排。"
        "在少量標註樣本與產線節拍限制下,如何同時維持瑕疵召回率與推論延遲,是本研究要回答的核心問題。",
    )
    _add_heading(doc, "1.1 研究背景", 2)
    _add_body(
        doc,
        "智慧製造產線對表面瑕疵的即時辨識需求日益提高,傳統 rule-based 影像處理在光照變化與材質反光下容易漏檢。"
        "近年 convolutional neural network 與 Vision Transformer 已能從 raw pixel 學習更具鑑別力的特徵,因此本研究以光學檢測為場域,探討深度學習模型在產線部署時的精度與延遲取捨。",
    )
    _add_body(
        doc,
        "本章先說明研究動機與問題定義,接著整理研究目的、研究範圍與論文章節安排。"
        "產線端常見的 scratch、dent 與 contamination 樣本分布極不均衡,若僅以 overall accuracy 評估,模型可能在少數類別上表現不佳。",
    )
    _add_body(
        doc,
        "本研究假設: 在固定相機解析度與曝光條件下,適度的 data augmentation 與 class-balanced sampling 能提升 recall,同時維持推論時間於 30 ms 以內。"
        "實務上仍需同時考慮相機  觸發延遲與 GPU 排程。",
    )
    _add_body(doc, "圖 1 系統整體架構圖")
    _add_body(
        doc,
        "如圖 1 所示,系統由影像擷取、前處理、模型推論與結果回寫四個模組組成。"
        "相機觸發後,影像先經灰階化與對比增強,再送入 GPU 推論服務,最後把 bounding box 與瑕疵類別寫回 MES。",
    )
    link_para = _add_body(doc, "公開資料集與實驗腳本之說明頁面見 ")
    _add_hyperlink(link_para, DEMO_HYPERLINK_URL, "https://example.org")
    _add_body(
        doc,
        "上述連結僅作為示範用外部參考,正式論文仍應改以文獻編號引用,並避免把未審稿網址直接寫入正文。",
    )

    _add_heading(doc, "第二章 文獻探討", 1)
    _add_body(
        doc,
        "本章回顧自動光學檢測與深度學習瑕疵辨識的相關研究,並指出既有方法在產線遷移時的限制。"
        "文獻整理依傳統影像處理、卷積神經網路與小樣本學習三條軸線展開。",
    )
    _add_heading(doc, "2.1 傳統光學檢測方法", 2)
    _add_body(
        doc,
        "早期自動光學檢測多依賴 thresholding、edge detection 與 template matching。"
        "這些方法計算成本低,但對材質紋理與輕微色差相當敏感,需要工程師反覆調整參數,難以直接遷移到新品項。",
    )
    _add_heading(doc, "2.2 深度學習於瑕疵分類", 2)
    _add_body(
        doc,
        "自從 AlexNet 在 ImageNet 取得突破後,工業界開始把 pretrained CNN 用於瑕疵分類與定位。"
        "ResNet 以 residual connection 緩解深層網路的梯度消失,EfficientNet 則以 compound scaling 在參數量與精度之間取得平衡。",
    )
    _add_body(
        doc,
        "針對小樣本場景,transfer learning 與 few-shot learning 被廣泛討論。"
        "不過,學術資料集的拍攝條件通常比真實產線穩定,因此 domain shift 仍是模型落地時必須正視的問題。",
    )
    _add_body(
        doc,
        "綜合既有研究可以發現: 若缺乏針對製程變異的資料增強策略,即使 backbone 更深,線上 precision 仍可能明顯下降。",
    )

    _add_heading(doc, "第三章 研究方法", 1)
    _add_body(
        doc,
        "本章描述資料蒐集、標註流程、模型訓練設定與評估指標。"
        "所有實驗均在相同硬體與影像前處理條件下進行,以便公平比較不同方法。",
    )
    _add_heading(doc, "3.1 資料蒐集與標註", 2)
    _add_body(
        doc,
        "本研究於合作工廠蒐集鋁合金外殼影像,並由兩位品保人員交叉標註瑕疵類別與位置。"
        "標註不一致的樣本會再交由第三人仲裁,以降低 label noise 對後續訓練的干擾。",
    )
    _add_body(doc, "表 1 實驗資料集統計")
    _add_body(
        doc,
        "訓練集、驗證集與測試集的樣本數與類別比例彙整於前表。"
        "其中 scratch 占比最高,contamination 樣本最少,因此訓練時採用 weighted sampling。",
    )
    _add_heading(doc, "3.2 模型訓練設定", 2)
    _add_body(
        doc,
        "訓練採用 AdamW optimizer,初始 learning rate 設為 1e-4,並以 cosine schedule 逐步衰減。"
        "為避免 overfitting,驗證集 loss 連續 8 個 epoch 未改善即提前停止。",
    )
    _add_body(doc, "圖 3 模型訓練收斂曲線")
    _add_body(
        doc,
        "訓練與驗證 loss 隨 epoch 下降的情形如前圖所示。"
        "約在第 40 個 epoch 後,驗證 loss 趨於平緩,代表模型已大致收斂,後續實驗皆以此檢查點進行評估。",
    )
    _add_body(
        doc,
        "最後,本研究以 precision、recall、F1-score 與平均推論延遲作為主要指標,並與傳統 template matching 基線比較,以確認深度學習方法在真實光學檢測任務上的效益。",
    )

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
