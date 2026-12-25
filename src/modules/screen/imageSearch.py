import atexit
import os
import threading
from concurrent.futures import ThreadPoolExecutor
import cv2
from modules.screen.screenshot import mssScreenshotNP
import numpy as np
from functools import lru_cache
from modules.screen.template_loader import load_template_for_display
from modules.screen.screenData import getScreenData

_PARALLEL_MATCH_MIN_WORK = 20_000_000
_TEMPLATE_POOL = None
_TEMPLATE_POOL_LOCK = threading.Lock()
_TEMPLATE_POOL_WORKERS = min(4, os.cpu_count() or 1)


def _get_template_pool():
    global _TEMPLATE_POOL
    if _TEMPLATE_POOL is None:
        with _TEMPLATE_POOL_LOCK:
            if _TEMPLATE_POOL is None:
                _TEMPLATE_POOL = ThreadPoolExecutor(
                    max_workers=_TEMPLATE_POOL_WORKERS,
                    thread_name_prefix="tplmatch",
                )
                atexit.register(_TEMPLATE_POOL.shutdown, wait=False)
    return _TEMPLATE_POOL


class TemplateTooLargeError(Exception):
    def __init__(self, template_size, image_size):
        self.template_size = template_size
        self.image_size = image_size
        super().__init__(f"Template size {template_size} is larger than image size {image_size}")

def templateMatch(smallImg, bigImg):
    th, tw = smallImg.shape[0], smallImg.shape[1]
    bh, bw = bigImg.shape[0], bigImg.shape[1]
    if th > bh or tw > bw:
        raise TemplateTooLargeError(
            template_size=(tw, th),  # (width, height)
            image_size=(bw, bh)      # (width, height)
        )
    out_h = bh - th + 1
    out_w = bw - tw + 1
    workers = _TEMPLATE_POOL_WORKERS
    if workers > 1 and out_h >= workers * 16 and out_h * out_w * th * tw >= _PARALLEL_MATCH_MIN_WORK:
        edges = np.linspace(0, out_h, workers + 1).astype(int)
        pieces = [(a, b) for a, b in zip(edges[:-1], edges[1:]) if b > a]
        if len(pieces) > 1:
            pool = _get_template_pool()
            futs = [
                pool.submit(cv2.matchTemplate, bigImg[a:b + th - 1], smallImg, cv2.TM_CCOEFF_NORMED)
                for a, b in pieces[:-1]
            ]
            last_a, last_b = pieces[-1]
            last_res = cv2.matchTemplate(bigImg[last_a:last_b + th - 1], smallImg, cv2.TM_CCOEFF_NORMED)
            res = np.vstack([fut.result() for fut in futs] + [last_res])
            return cv2.minMaxLoc(res)
    res = cv2.matchTemplate(bigImg, smallImg, cv2.TM_CCOEFF_NORMED)
    return cv2.minMaxLoc(res)

# helpers for safe matching / conversions
def _to_uint8(img):
    if img is None:
        return None
    if img.dtype != np.uint8:
        try:
            img = img.astype(np.uint8)
        except Exception:
            return None
    return img

def _ensure_channel_compat(template, image):
    """
    Ensure template and image have matching channel counts for matchTemplate.
    Returns (template, image) possibly converted.
    """
    if template is None or image is None:
        return template, image

    if template.ndim == 2 and image.ndim == 3:
        template = cv2.cvtColor(template, cv2.COLOR_GRAY2BGR)
    if template.ndim == 3 and image.ndim == 2:
        image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)

    return template, image

# Cache resized in-memory templates keyed by identity, holding a ref to the source
# array so its id cannot be reused by a different template while cached.
_numpy_resize_cache = {}
_NUMPY_RESIZE_CACHE_MAX = 64


def _cached_resized_numpy(img, scale, resize_interp):
    """Resize a numpy template once per (identity, shape, scale, interp) and reuse it."""
    if scale == 1.0:
        return img
    new_w = max(1, int(round(img.shape[1] * scale)))
    new_h = max(1, int(round(img.shape[0] * scale)))
    key = (id(img), img.shape, img.dtype.str, new_w, new_h, int(resize_interp))
    cached = _numpy_resize_cache.get(key)
    if cached is not None and cached[0] is img:
        return cached[1]
    try:
        resized = cv2.resize(img, (new_w, new_h), interpolation=resize_interp)
    except Exception:
        return None
    if len(_numpy_resize_cache) >= _NUMPY_RESIZE_CACHE_MAX:
        _numpy_resize_cache.clear()
    _numpy_resize_cache[key] = (img, resized)
    return resized


# helper cache for resized templates loaded from disk

@lru_cache(maxsize=128)
def _cached_resized_from_path(path_base, scale_key, need_alpha, display_type):
    """
    Return a resized template loaded from `path_base`.
    - path_base: string without extension (matching load_template_for_display convention)
    - scale_key: int, e.g. int(scale * 1000)
    - need_alpha: bool, whether to preserve alpha channel (True) or convert BGRA->BGR (False)
    - display_type: part of the cache key so a display switch doesn't reuse old-scale templates
    """
    try:
        scale = scale_key / 1000.0
        img = load_template_for_display(path_base, display_type)  # ensures display-specific asset selection
    except Exception:
        return None

    if img is None:
        return None

    if not need_alpha and img.ndim == 3 and img.shape[2] == 4:
        img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)

    h, w = img.shape[:2]
    new_w = max(1, int(round(w * scale)))
    new_h = max(1, int(round(h * scale)))

    interp = cv2.INTER_LINEAR if scale > 1 else cv2.INTER_AREA
    try:
        resized = cv2.resize(img, (new_w, new_h), interpolation=interp)
    except Exception:
        return None
    return resized


# Half-size templates smaller than this on either side carry too little detail to rule a match out.
_PRESCREEN_MIN_SIDE = 8
# How far below the threshold a half-size match has to score before the full-size one is skipped.
_PRESCREEN_MARGIN = 0.25


def _halved(img):
    """Half size, smoothed first: thin text halved on an odd pixel otherwise looks different from the same text on an even one."""
    h, w = img.shape[0] // 2, img.shape[1] // 2
    return cv2.resize(cv2.GaussianBlur(img, (0, 0), 1)[:h * 2, :w * 2], (w, h), interpolation=cv2.INTER_AREA)


def _halfSizeRulesOut(template, halfScreen, threshold):
    """True when a half-size match scores too low for the full-size match to reach the threshold.
    It costs a small part of the full-size match, and never decides that something was found."""
    if min(template.shape[:2]) // 2 - 2 < _PRESCREEN_MIN_SIDE:
        return False
    try:
        # the outermost pixels are smoothed with whatever is behind the template, so they are left out
        _, score, _, _ = templateMatch(_halved(template)[1:-1, 1:-1], halfScreen)
    except (TemplateTooLargeError, cv2.error):
        return False
    return score < threshold - _PRESCREEN_MARGIN


def locateImageOnScreen(target, x, y, w, h, threshold=0, scales=None, return_scale=False, resize_interp=cv2.INTER_AREA, early_exit_thresh=0.995, prescreen=False):
    """
    Scale-aware locateImageOnScreen replacement.

    - `target` may be:
        * a numpy image (BGR/BGRA) already loaded, or
        * a path string like "./images/menu/honeybar" or "./images/menu/honeybar.png".
          When a path string is given, the loader will prefer display-specific assets
          (e.g. honeybar-retina.png) and cache reads/resizes.
    - `scales`: optional iterable of scale factors to try (e.g. [1.0, 2.0, 0.95, 1.05]).
      If None, the function builds a small list including the display "multi".
    - Returns (max_val, max_loc) or (max_val, max_loc, scale) if return_scale True.
    - `prescreen`: for a large area that usually holds no match. On a retina display each
      full-size match is skipped when a quick half-size one shows there is nothing close to it.
    - Returns None when no match reaches `threshold`.
    """
    return locateImageInScreen(target, captureRegionBGR(x, y, w, h), threshold, scales, return_scale, resize_interp, early_exit_thresh, prescreen)


def findPixel(window, x1, y1, x2, y2, color=0x000000, variation=0):
    """First pixel within `variation` per channel of 0xRRGGBB `color` in an inclusive
    window-relative rectangle, as (x, y), or None.

    Rows are scanned from y1 toward y2 and each row from x1 toward x2, so x2 < x1 or
    y2 < y1 scans backwards. That decides which of several matches comes first.
    Source patterns truncate coordinates before capturing, including rows just outside
    the window. Retina captures are sampled in logical window pixels.
    """
    x1, y1, x2, y2 = int(x1), int(y1), int(x2), int(y2)
    width, height = abs(x2 - x1) + 1, abs(y2 - y1) + 1
    screen = captureLogicalBGR(window.mx + min(x1, x2), window.my + min(y1, y2), width, height)
    return _firstMatch(screen, x1, y1, x2, y2, color, variation)


def captureLogicalBGR(x, y, width, height):
    """captureRegionBGR, sampled down to width x height logical pixels on a retina display."""
    screen = captureRegionBGR(x, y, width, height)
    if screen.shape[:2] != (height, width):
        screen = cv2.resize(screen, (width, height), interpolation=cv2.INTER_NEAREST_EXACT)
    return screen


def findPixelInFrame(frame, x1, y1, x2, y2, color=0x000000, variation=0):
    """findPixel on a frame from captureLogicalBGR of the whole window, so several searches
    share one screenshot. The rectangle must lie inside the frame."""
    x1, y1, x2, y2 = int(x1), int(y1), int(x2), int(y2)
    region = frame[min(y1, y2):max(y1, y2) + 1, min(x1, x2):max(x1, x2) + 1]
    return _firstMatch(region, x1, y1, x2, y2, color, variation)


def _firstMatch(screen, x1, y1, x2, y2, color, variation):
    width = screen.shape[1]
    bgr = np.array([color & 255, color >> 8 & 255, color >> 16 & 255])
    hits = cv2.inRange(screen, np.clip(bgr - variation, 0, 255).astype(np.uint8),
                       np.clip(bgr + variation, 0, 255).astype(np.uint8)) > 0
    if x2 < x1:
        hits = hits[:, ::-1]
    if y2 < y1:
        hits = hits[::-1]
    first = int(hits.argmax())
    if not hits.flat[first]:
        return None
    row, col = divmod(first, width)
    return (x1 - col if x2 < x1 else x1 + col), (y1 - row if y2 < y1 else y1 + row)


def findBlackPixel(window, x1, x2, y):
    """First exact black pixel on an inclusive window-relative row, or None.
    Kept for installed pattern files; new code calls findPixel."""
    hit = findPixel(window, x1, y, x2, y)
    return None if hit is None else hit[0]


def captureRegionBGR(x, y, w, h):
    """Screenshot a region as a BGR array, for passing to locateImageInScreen."""
    return cv2.cvtColor(mssScreenshotNP(x, y, w, h), cv2.COLOR_BGRA2BGR)


def locateImageInScreen(target, screen, threshold=0, scales=None, return_scale=False, resize_interp=cv2.INTER_AREA, early_exit_thresh=0.995, prescreen=False):
    """locateImageOnScreen on an already captured BGR screen, so several templates can share one screenshot."""
    screen = _to_uint8(screen)
    if screen is None:
        return None

    display_type = getScreenData().get("display_type", "")

    # If target is a string path, use the loader which prefers display-specific assets and caches results.
    is_path = isinstance(target, str)
    base = None
    if is_path:
        # allow target with extension or without
        base = target
        if base.lower().endswith(('.png', '.jpg', '.jpeg', '.bmp', '.webp')):
            base = base.rsplit('.', 1)[0]
        try:
            img_target = load_template_for_display(base, display_type)
        except Exception:
            return None
        if img_target is None:
            return None
        # For non-masked matching we can drop alpha channel now so template and screen match (3 channels)
        if img_target.ndim == 3 and img_target.shape[2] == 4:
            img_target = cv2.cvtColor(img_target, cv2.COLOR_BGRA2BGR)
    else:
        img_target = target

    # Validate template shape
    try:
        t_h, t_w = img_target.shape[:2]
    except Exception:
        return None

    if scales is None:
        multi = 2 if display_type == "retina" else 1
        # include 1.0, multi, and reciprocal scales (handles retina asset on non-retina screen)
        candidates = {1.0, multi, 1.0/multi}
        neighbors = [0.95, 1.05]
        for c in list(candidates):
            for n in neighbors:
                candidates.add(round(c*n, 3))
        scales = sorted(candidates, reverse=True)

    # only a retina capture has detail to spare at half size
    half_screen = _halved(screen) if prescreen and threshold > 0 and display_type == "retina" and min(screen.shape[:2]) > 1 else None

    best_val = -1.0
    best_loc = None
    best_scale = None
    direct_matched = False

    # Templates are already display-scaled, so the unscaled match usually
    # clears the threshold and the other scales are only tried on a miss.
    if 1.0 in scales:
        try:
            # prepare types
            tt, ss = _ensure_channel_compat(_to_uint8(img_target), screen)
            if tt is None or ss is None:
                raise Exception("Invalid images for direct match")
            if half_screen is not None and _halfSizeRulesOut(tt, half_screen, threshold):
                val = -1.0
            else:
                _, val, _, loc = templateMatch(tt, ss)
            direct_matched = True
            if val > best_val:
                best_val, best_loc, best_scale = val, loc, 1.0
                if best_val >= threshold and (threshold > 0 or best_val >= early_exit_thresh):
                    return (best_val, best_loc) if not return_scale else (best_val, best_loc, best_scale)
        except TemplateTooLargeError:
            # if template is larger than screen, we'll try scaled-down variants below
            pass
        except Exception:
            # ignore other direct-match errors, proceed to scaled attempts
            pass

    # Try the list of scales (resizing the template as needed)
    for scale in scales:
        # the direct match above already scored the unscaled template
        if direct_matched and scale == 1.0:
            continue
        new_w = max(1, int(round(t_w * scale)))
        new_h = max(1, int(round(t_h * scale)))

        if new_h > screen.shape[0] or new_w > screen.shape[1]:
            continue

        if is_path:
            scale_key = int(round(scale * 1000))
            resized = _cached_resized_from_path(base, scale_key, False, display_type)
            if resized is None:
                continue
        else:
            resized = _cached_resized_numpy(img_target, scale, resize_interp)
            if resized is None:
                continue

        # ensure types and channels
        resized = _to_uint8(resized)
        if resized is None:
            continue
        tt, ss = _ensure_channel_compat(resized, screen)
        if tt is None or ss is None:
            continue
        if half_screen is not None and _halfSizeRulesOut(tt, half_screen, threshold):
            continue

        try:
            _, max_val, _, max_loc = templateMatch(tt, ss)
        except TemplateTooLargeError:
            continue
        except Exception:
            continue

        if max_val > best_val:
            best_val = max_val
            best_loc = max_loc
            best_scale = scale

        if best_val >= early_exit_thresh:
            break

    if best_val < threshold:
        return None

    if return_scale:
        return (best_val, best_loc, best_scale)
    return (best_val, best_loc)

# used for locating templates with transparency
# this is done by template matching with the gray color space
def _to_gray(img):
    if img is None:
        return None
    if img.ndim == 3 and img.shape[2] == 4:
        return cv2.cvtColor(img, cv2.COLOR_BGRA2GRAY)
    if img.ndim == 3 and img.shape[2] == 3:
        return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if img.ndim == 2:
        return img
    return None

def _to_bgr(img):
    if img is not None and img.ndim == 3 and img.shape[2] == 4:
        return cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    return img

#colour=True matches in colour: grayscale matching ignores contrast, so a faded or darker copy of an icon scores as high as the real one
def locateTransparentImage(target, screen, threshold, colour=False):
    convert = _to_bgr if colour else _to_gray
    screen_gray = convert(screen)
    target_gray = convert(target)
    if screen_gray is None or target_gray is None:
        return None
    try:
        _, max_val, _, max_loc = templateMatch(target_gray, screen_gray)
    except TemplateTooLargeError:
        return None
    if max_val < threshold: return None
    return (max_val, max_loc)
    
def locateTransparentImageOnScreen(target, x,y,w,h, threshold = 0):
    screen = mssScreenshotNP(x,y,w,h)
    return locateTransparentImage(target, screen, threshold)

_masked_scale_cache = {}
_MASKED_SCALE_CACHE_MAX = 64


def locateMaskedImage(template, screen, scales, maxDiff):
    """Best match of a BGRA template in a BGR screen, comparing only the template's opaque pixels so the
    background behind it doesn't matter. Tries each scale and returns (x, y, w, h), or None when the
    best normalised difference is above maxDiff (0 is identical)."""
    best = None
    for scale in scales:
        cache_key = (id(template), template.shape, template.dtype.str, float(scale))
        cached = _masked_scale_cache.get(cache_key)
        if cached is None or cached[0] is not template:
            resized = cv2.resize(template, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
            mask = cv2.merge([(resized[:, :, 3] > 200).astype(np.uint8) * 255] * 3)
            cached = (template, resized[:, :, :3], mask, resized.shape[0], resized.shape[1])
            if len(_masked_scale_cache) >= _MASKED_SCALE_CACHE_MAX:
                _masked_scale_cache.clear()
            _masked_scale_cache[cache_key] = cached
        _, color, mask, h, w = cached
        if h > screen.shape[0] or w > screen.shape[1]:
            continue
        diff, _, loc, _ = cv2.minMaxLoc(cv2.matchTemplate(screen, color, cv2.TM_SQDIFF_NORMED, mask=mask))
        if diff <= maxDiff and (best is None or diff < best[0]):
            best = (diff, loc[0], loc[1], w, h)
    return best[1:] if best else None

def locateTransparentImagesOnScreen(target, x,y,w,h, threshold):
    """Every copy of the template on screen, as (score, (x, y)) best first. A match within half a template of a better one is the same copy."""
    screen_gray = _to_gray(mssScreenshotNP(x,y,w,h))
    target_gray = _to_gray(target)
    if screen_gray is None or target_gray is None or target_gray.shape[0] > screen_gray.shape[0] or target_gray.shape[1] > screen_gray.shape[1]:
        return []
    res = cv2.matchTemplate(screen_gray, target_gray, cv2.TM_CCOEFF_NORMED)
    th, tw = target_gray.shape[:2]
    found = []
    for score, py, px in sorted(((res[py, px], py, px) for py, px in zip(*np.where(res >= threshold))), reverse=True):
        if all(abs(px - fx) >= tw // 2 or abs(py - fy) >= th // 2 for _, (fx, fy) in found):
            found.append((float(score), (int(px), int(py))))
    return found


def findColorObjectRGB(img, rgbTarget, variance=0, kernel=None, mode="point", best=1, draw=False):
    """
    Quickly find objects of a specific color in the RGB range with variance.

    Args:
        img (numpy.ndarray): Input image in BGR format.
        rgbTarget (tuple): Target RGB color (R, G, B), values 0-255.
        variance (int): Allowed variation (0-255) for each color component.
        kernel (numpy.ndarray): Kernel for erosion (optional).
        mode (str): "point" to return center of bounding box, "box" to return bounding boxes.
        best (int): Number of top contours to return (default 1).
        draw (bool): Whether to draw bounding boxes on the image.

    Returns:
        tuple or list: Coordinates of the center or bounding boxes.
    """
    
    imgRGB = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    
    lower_bound = np.clip(np.array(rgbTarget) - variance, 0, 255).astype(np.uint8)
    upper_bound = np.clip(np.array(rgbTarget) + variance, 0, 255).astype(np.uint8)
    
    binary_mask = cv2.inRange(imgRGB, lower_bound, upper_bound)
    
    if kernel is not None:
        binary_mask = cv2.erode(binary_mask, kernel, iterations=1)
    
    contours, _ = cv2.findContours(binary_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    
    if not contours:
        return None
    
    if best > 1:
        contours = sorted(contours, key=cv2.contourArea, reverse=True)[:best]
    
    results = []
    for contour in (contours if best > 1 else [max(contours, key=cv2.contourArea)]):
        x, y, w, h = cv2.boundingRect(contour)
        results.append((x + w // 2, y + h // 2) if mode == "point" else (x, y, w, h))
        if draw:
            cv2.rectangle(img, (x, y), (x + w, y + h), (0, 0, 255), 2)
    
    if draw:
        cv2.imshow("Result", img)
        cv2.waitKey(0)
        cv2.destroyAllWindows()
    
    return results if best > 1 else results[0]


def colorObjectPresent(img, rgbTarget, variance=0, kernel=None):
    """findColorObjectRGB's mode="box" truth test, without the RGB conversion or contours:
    True when the colour is in range anywhere, or when eroding its mask leaves a pixel."""
    bgr = np.array([rgbTarget[2], rgbTarget[1], rgbTarget[0]])
    mask = cv2.inRange(img, np.clip(bgr - variance, 0, 255).astype(np.uint8),
                       np.clip(bgr + variance, 0, 255).astype(np.uint8))
    if cv2.countNonZero(mask) == 0:
        return False
    if kernel is None:
        return True
    return cv2.countNonZero(cv2.erode(mask, kernel)) > 0
