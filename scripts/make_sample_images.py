"""デモ用の架空の書類画像（介護保険被保険者証・診察券）を作る。

実在の人物・番号ではない。画像には「見本・架空」の透かしを入れる。
実行: `python scripts/make_sample_images.py`（Windows の日本語フォントを使う）
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT_DIR = Path(__file__).resolve().parent.parent / "samples" / "images"
FONT_CANDIDATES = (
    "C:/Windows/Fonts/BIZ-UDGothicR.ttc",
    "C:/Windows/Fonts/meiryo.ttc",
    "C:/Windows/Fonts/msgothic.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
)
INK = (40, 40, 48)
LINE = (90, 90, 100)


def _font(size: int) -> ImageFont.FreeTypeFont:
    """使える日本語フォントを探して返す。"""
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    raise FileNotFoundError("日本語フォントが見つかりません")


def _watermark(img: Image.Image) -> Image.Image:
    """「見本・架空」の透かしを斜めに入れる。"""
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.text(
        (img.width * 0.18, img.height * 0.32), "見本・架空", font=_font(int(img.height * 0.2)), fill=(220, 40, 40, 70)
    )
    layer = layer.rotate(18, center=(img.width / 2, img.height / 2))
    return Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")


def make_kaigo_card() -> Image.Image:
    """介護保険被保険者証（第1面を簡略化したもの）を描く。"""
    w, h = 1200, 820
    img = Image.new("RGB", (w, h), (252, 226, 232))
    d = ImageDraw.Draw(img)
    d.rectangle((30, 30, w - 30, h - 30), outline=LINE, width=3)
    d.text((w / 2, 80), "介護保険被保険者証", font=_font(48), fill=INK, anchor="mm")
    rows = [
        ("番号", "0000123456"),
        ("住所", "架空県みどり市さくら町1丁目2番3号"),
        ("フリガナ", "ヤマダ　ハナ"),
        ("氏名", "山田　ハナ"),
        ("生年月日", "昭和20年4月3日"),
        ("性別", "女"),
        ("交付年月日", "令和2年3月10日"),
        ("保険者番号並びに\n保険者の名称", "999999　みどり市"),
    ]
    top = 140
    row_h = 78
    label_w = 300
    for i, (label, value) in enumerate(rows):
        y = top + i * row_h
        d.rectangle((60, y, w - 60, y + row_h), outline=LINE, width=2)
        d.line((60 + label_w, y, 60 + label_w, y + row_h), fill=LINE, width=2)
        d.multiline_text((80, y + row_h / 2), label, font=_font(26), fill=INK, anchor="lm", spacing=2)
        d.text((60 + label_w + 24, y + row_h / 2), value, font=_font(34), fill=INK, anchor="lm")
    d.ellipse((w - 190, top + 7 * row_h + 8, w - 120, top + 8 * row_h - 8), outline=(200, 40, 40), width=3)
    d.text((w - 155, top + 7.5 * row_h), "印", font=_font(30), fill=(200, 40, 40), anchor="mm")
    return _watermark(img)


def make_shinsatsuken() -> Image.Image:
    """診察券（表面と受診日の欄）を描く。"""
    w, h = 1100, 680
    img = Image.new("RGB", (w, h), (236, 246, 240))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((24, 24, w - 24, h - 24), radius=36, outline=(60, 130, 100), width=4)
    d.rectangle((24, 24, w - 24, 130), fill=(60, 130, 100))
    d.text((70, 77), "青葉内科クリニック", font=_font(52), fill=(255, 255, 255), anchor="lm")
    d.text((w - 70, 77), "診察券", font=_font(36), fill=(255, 255, 255), anchor="rm")
    d.text((70, 175), "内科・循環器内科", font=_font(30), fill=INK, anchor="lm")
    d.text((70, 225), "〒000-0000　みどり市さくら町4-5-6", font=_font(28), fill=INK, anchor="lm")
    d.text((70, 270), "TEL 000-0000-3333", font=_font(28), fill=INK, anchor="lm")
    d.text((70, 340), "診察券番号　00-4567", font=_font(30), fill=INK, anchor="lm")
    d.text((70, 390), "お名前　　　山田　ハナ　様", font=_font(34), fill=INK, anchor="lm")
    d.text((70, 460), "受診日", font=_font(28), fill=INK, anchor="lm")
    dates = ["4/18", "5/23", "6/20", "7/18", "8/20", ""]
    cell = 150
    for i, text in enumerate(dates):
        x = 70 + i * cell
        d.rectangle((x, 490, x + cell, 590), outline=LINE, width=2)
        d.text((x + cell / 2, 540), text, font=_font(34), fill=(30, 60, 140), anchor="mm")
    d.text(
        (w - 70, 630), "受付時間 9:00〜12:00 / 15:00〜18:00（木・日・祝 休診）", font=_font(20), fill=INK, anchor="rm"
    )
    return _watermark(img)


def main() -> None:
    """2枚の画像を samples/images/ に保存する。"""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    make_kaigo_card().save(OUT_DIR / "kaigo_card.png", optimize=True)
    make_shinsatsuken().save(OUT_DIR / "shinsatsuken.png", optimize=True)
    print(f"保存しました: {OUT_DIR}")


if __name__ == "__main__":
    main()
