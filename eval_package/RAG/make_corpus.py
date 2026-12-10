import argparse
import json
import os

from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

LINE_CHARS = 36
LINE_HEIGHT = 20
MARGIN_LEFT = 50
MARGIN_TOP = 60


def register_font():
    try:
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
        return "STSong-Light"
    except Exception:
        candidates = [
            r"C:\Windows\Fonts\simsun.ttc",
            r"C:\Windows\Fonts\msyh.ttc",
        ]
        for path in candidates:
            if os.path.exists(path):
                pdfmetrics.registerFont(TTFont("CJKFont", path, subfontIndex=0))
                return "CJKFont"
        raise RuntimeError("未找到可用中文字体，请安装 reportlab 的 CJK 支持或系统宋体")


def wrap_text(text, size):
    lines = []
    for i in range(0, len(text), size):
        lines.append(text[i:i + size])
    return lines


def draw_page(c, page, font_name):
    width, height = A4
    y = height - MARGIN_TOP
    c.setFont(font_name, 16)
    title = "第 %d 页  %s" % (page["page_no"], page.get("title", ""))
    c.drawString(MARGIN_LEFT, y, title)
    y -= 36
    c.setFont(font_name, 12)
    for paragraph in page["paragraphs"]:
        for line in wrap_text(paragraph, LINE_CHARS):
            c.drawString(MARGIN_LEFT, y, line)
            y -= LINE_HEIGHT
        y -= 8


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", default=os.path.join(os.path.dirname(__file__), "corpus.json"))
    parser.add_argument("--out", default="data/eval_corpus")
    args = parser.parse_args()

    with open(args.corpus, "r", encoding="utf-8") as f:
        data = json.load(f)

    os.makedirs(args.out, exist_ok=True)
    font_name = register_font()

    total_pages = 0
    for doc in data["documents"]:
        path = os.path.join(args.out, doc["filename"])
        pdf = canvas.Canvas(path, pagesize=A4)
        pdf.setTitle(doc["filename"])
        for page in doc["pages"]:
            draw_page(pdf, page, font_name)
            pdf.showPage()
        pdf.save()
        total_pages += len(doc["pages"])
        print("已生成 %s，共 %d 页" % (path, len(doc["pages"])))

    print("完成，共 %d 个文档，%d 页" % (len(data["documents"]), total_pages))


if __name__ == "__main__":
    main()
