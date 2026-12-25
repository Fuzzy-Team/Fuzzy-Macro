"""The matcher in NumPy, with the same functions and results as the compiled extension. Used on Linux, where
the extension isn't built."""
import base64
import binascii
import io

import numpy as np
from PIL import Image


def create_bitmap_from_base64(base64_string):
    """The image in a base64 string as RGBA, or None if it can't be read."""
    try:
        return Image.open(io.BytesIO(base64.b64decode(base64_string))).convert("RGBA")
    except (binascii.Error, OSError) as error:
        print(f"Error processing base64 string: {error}")
        return None


def _candidates(main_image, bitmap_image, x, y, w, h, variance):
    """Column and row of every match, left to right and then top to bottom."""
    nowhere = np.empty(0, int), np.empty(0, int)
    bitmap = np.asarray(bitmap_image if bitmap_image.mode == "RGBA" else bitmap_image.convert("RGB"), np.uint8)
    rows, columns = np.nonzero(bitmap[:, :, 3] > 128) if bitmap.shape[2] == 4 else np.nonzero(np.ones(bitmap.shape[:2]))
    if not rows.size:
        return nowhere

    height, width = bitmap.shape[:2]
    left, top = max(0, x), max(0, y)
    # -1 is no limit, as in the extension
    right = main_image.width if w is None or w == -1 else min(main_image.width, x + w)
    bottom = main_image.height if h is None or h == -1 else min(main_image.height, y + h)
    right, bottom = min(right, main_image.width - width + 1), min(bottom, main_image.height - height + 1)
    if left >= right or top >= bottom:
        return nowhere

    screen = np.asarray(main_image.crop((left, top, right + width - 1, bottom + height - 1)).convert("RGB"), np.uint8)
    variance = max(0, min(255, variance))
    pixels = bitmap[rows, columns, :3].astype(int)
    low, high = np.clip(pixels - variance, 0, 255).astype(np.uint8), np.clip(pixels + variance, 0, 255).astype(np.uint8)

    # Rare colours rule out the most places, so start with the pixels whose colour the bitmap has least of.
    _, group, count = np.unique(pixels, axis=0, return_inverse=True, return_counts=True)
    order = np.argsort(count[group.reshape(-1)], kind="stable")

    # The first pixel is checked everywhere at once and the rest only where every earlier one matched.
    first = order[0]
    area = screen[rows[first]:rows[first] + bottom - top, columns[first]:columns[first] + right - left]
    matches = ((area >= low[first]) & (area <= high[first])).all(axis=2)
    found_x, found_y = np.nonzero(matches.T)
    for pixel in order[1:]:
        if not found_x.size:
            break
        colour = screen[found_y + rows[pixel], found_x + columns[pixel]]
        keep = ((colour >= low[pixel]) & (colour <= high[pixel])).all(axis=1)
        found_x, found_y = found_x[keep], found_y[keep]
    return found_x + left, found_y + top


def find_bitmap_cython(main_image, bitmap_image, x=0, y=0, w=None, h=None, variance=0):
    """(x, y) of the leftmost match, the top one if several share a column, or None."""
    found_x, found_y = _candidates(main_image, bitmap_image, x, y, w, h, variance)
    return (int(found_x[0]), int(found_y[0])) if found_x.size else None


def find_all_bitmap_cython(main_image, bitmap_image, x=0, y=0, w=None, h=None, variance=0, max_matches=-1):
    """(x, y) of every match, or of the first max_matches when it is above 0."""
    found_x, found_y = _candidates(main_image, bitmap_image, x, y, w, h, variance)
    matches = list(zip(found_x.tolist(), found_y.tolist()))
    return matches[:max_matches] if max_matches > 0 else matches
