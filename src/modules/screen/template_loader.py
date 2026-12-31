import os
import cv2
import numpy as np
from modules.screen.screenData import getScreenData
from functools import lru_cache

def read_image(path, flags=cv2.IMREAD_UNCHANGED):
    """cv2.imread for a full path, or None if it can't be read. On Windows cv2.imread can't open a file in a
    folder with letters like é or 中 in its name."""
    try:
        return cv2.imdecode(np.fromfile(path, dtype=np.uint8), flags)
    except (OSError, cv2.error):
        return None


def load_template_for_display(path_without_ext, display_type=None):
    # Callers that load several templates for one search pass the display type they read.
    if display_type is None:
        display_type = getScreenData().get("display_type", "")
    return _load_template_for_display(path_without_ext, display_type)


@lru_cache(maxsize=256)
def _load_template_for_display(path_without_ext, display_type):
    """
    path_without_ext: full path without the extension suffix, e.g. "./images/menu/honeybar"
    Behavior:
      - tries path + f"-{display_type}.png" first (e.g. honeybar-retina.png)
      - else tries path + ".png"
      - scales the chosen image by the display multi if required
    Returns: numpy array (BGR or BGRA) ready for OpenCV use
    """
    multi = 2 if display_type == "retina" else 1

    # likely filenames
    ext = ".png"
    retina_path = f"{path_without_ext}-{display_type}{ext}"
    base_path = f"{path_without_ext}{ext}"

    # pick file to load: prefer display-specific
    chosen = None
    if os.path.exists(retina_path):
        chosen = retina_path
    elif os.path.exists(base_path):
        chosen = base_path
    if chosen is None:
        raise FileNotFoundError(f"No template found for {path_without_ext} (tried {retina_path} and {base_path})")

    img = read_image(chosen)
    if img is None:
        raise IOError(f"Failed to read image {chosen}")

    # If chosen file is already the display-specific asset, keep as-is.
    filename = os.path.basename(chosen)
    if display_type and f"-{display_type}" in filename:
        # If the asset matches display_type, return it directly (most accurate & fastest)
        return img

    # Otherwise scale based on the 'multi' (retina factor) if multi != 1
    if multi != 1:
        h, w = img.shape[:2]
        new_w = max(1, int(round(w * multi)))
        new_h = max(1, int(round(h * multi)))
        return cv2.resize(img, (new_w, new_h), interpolation=cv2.INTER_LINEAR)

    return img
