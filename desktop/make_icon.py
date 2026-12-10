#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成桌面版图标 icon.png（256×256），不依赖外部素材。"""
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent / "app" / "icon.png"
S = 256

img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)

# 底：圆角深色方块
d.rounded_rectangle((8, 8, S - 8, S - 8), radius=54, fill=(16, 21, 28, 255),
                    outline=(40, 52, 70, 255), width=3)

# 文档：浅蓝圆角矩形 + 折角
d.rounded_rectangle((62, 46, 194, 214), radius=18, fill=(91, 140, 255, 255))
d.polygon([(194, 46), (194, 96), (144, 46)], fill=(42, 78, 158, 255))
d.rounded_rectangle((150, 40, 200, 100), radius=14, fill=(16, 21, 28, 255))

# 文字行
for i, y in enumerate((120, 150, 180)):
    x2 = 168 if i < 2 else 138
    d.rounded_rectangle((86, y, x2, y + 12), radius=6, fill=(240, 245, 255, 235))

img.save(OUT)
print(f"已生成：{OUT}（{OUT.stat().st_size} bytes）")
