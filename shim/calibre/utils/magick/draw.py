# -*- coding: utf-8 -*-
"""calibre.utils.magick.draw：thumbnail（mybooks import 为 generate_thumbnail）。"""
from ..img import scale_image


def thumbnail(data, width=60, height=80, compression_type="jpeg", as_png=False):
    return scale_image(data, width, height, compression_type, as_png)
