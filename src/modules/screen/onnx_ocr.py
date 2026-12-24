"""Text reading with a text detector and a line recognizer run through onnxruntime.

Used where Apple Vision isn't available (Windows). It needs only numpy, OpenCV, Pillow and
onnxruntime, so the macro doesn't have to install torch. readText(image) returns
[(box, text, confidence), ...], one entry per line of text, sorted top to bottom.
"""
import math
import os
import threading

import cv2
import numpy as np
from PIL import Image

from modules.misc import modelManager

# The recognizer's output classes, after class 0 (the CTC blank).
CHARACTERS = "0123456789!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~ €ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
LINE_HEIGHT = 64  # the recognizer's input height

# Detection settings
CANVAS_SIZE = 2560
TEXT_THRESHOLD = 0.7
LINK_THRESHOLD = 0.4
LOW_TEXT = 0.4
# Grouping detected words into lines
SLOPE_THS = 0.1
YCENTER_THS = 0.5
HEIGHT_THS = 0.5
WIDTH_THS = 0.5
ADD_MARGIN = 0.1
MIN_SIZE = 20
# A line read with less confidence than this is read again with its contrast raised
CONTRAST_THS = 0.1
ADJUST_CONTRAST = 0.5

_sessions = None
_inputNames = None
_sessionLock = threading.Lock()


def load():
    """The detector and recognizer sessions, loaded on first use. Downloads the models if needed."""
    global _sessions, _inputNames
    if _sessions is not None:
        return _sessions
    with _sessionLock:
        if _sessions is None:
            import onnxruntime
            result = modelManager.ensure_missing_models(modelManager.TEXT_MODELS)
            if result["failures"]:
                raise RuntimeError("Could not download the text reading models: {}".format(result["failures"]))
            options = onnxruntime.SessionOptions()
            # The arena would keep the working memory of the largest read for as long as the process runs
            options.enable_cpu_mem_arena = False
            # Idle worker threads would otherwise busy-wait for more work after each read
            if hasattr(options, "add_session_config_entry"):  # missing from the old releases old Macs get
                options.add_session_config_entry("session.intra_op.allow_spinning", "0")
            sessions = tuple(
                onnxruntime.InferenceSession(os.path.join(modelManager.MODEL_DIR, name), options, providers=["CPUExecutionProvider"])
                for name in modelManager.TEXT_MODELS  # detector, then recognizer
            )
            _inputNames = tuple(session.get_inputs()[0].name for session in sessions)
            _sessions = sessions
    return _sessions


def _run(session, x, input_name=None):
    if input_name is None:
        input_name = session.get_inputs()[0].name
    return session.run(None, {input_name: x})[0]


def _toColorAndGrey(image):
    """The colour image the detector reads and the grey image the recognizer reads. A 3-channel
    image is used as given; a 4-channel one is taken as RGBA."""
    image = np.asarray(image)
    if image.ndim == 2:
        return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR), image
    if image.shape[2] == 1:
        grey = np.squeeze(image)
        return cv2.cvtColor(grey, cv2.COLOR_GRAY2BGR), grey
    if image.shape[2] == 4:
        image = cv2.cvtColor(image[:, :, :3], cv2.COLOR_RGB2BGR)
    return image, cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


# Detection

_DETECTOR_MEAN = np.array([0.485 * 255.0, 0.456 * 255.0, 0.406 * 255.0], dtype=np.float32)
_DETECTOR_STD = np.array([0.229 * 255.0, 0.224 * 255.0, 0.225 * 255.0], dtype=np.float32)
_DETECTOR_PAD_VALUES = ((np.zeros(3, dtype=np.float32) - _DETECTOR_MEAN) / _DETECTOR_STD).astype(np.float32)


def _detectorInput(image):
    """Scale the image so its long side is at most CANVAS_SIZE, pad it to multiples of 32 and
    normalise it. Returns the input and the scale used."""
    height, width = image.shape[:2]
    ratio = min(CANVAS_SIZE, max(height, width)) / max(height, width)
    targetH, targetW = int(height * ratio), int(width * ratio)
    resized = cv2.resize(image, (targetW, targetH), interpolation=cv2.INTER_LINEAR)
    padH = targetH + (-targetH) % 32
    padW = targetW + (-targetW) % 32
    channels = image.shape[2]
    out = np.empty((1, channels, padH, padW), dtype=np.float32)
    chw = out[0]
    for c in range(channels):
        plane = chw[c]
        region = plane[:targetH, :targetW]
        np.copyto(region, resized[:, :, c])
        region -= _DETECTOR_MEAN[c]
        region /= _DETECTOR_STD[c]
        padVal = _DETECTOR_PAD_VALUES[c]
        if padH != targetH:
            plane[targetH:, :] = padVal
        if padW != targetW:
            plane[:targetH, targetW:] = padVal
    return out, ratio


def _wordBoxes(textmap, linkmap):
    """Four-corner boxes, clockwise from the top left, around each word in the score maps."""
    mapH, mapW = textmap.shape
    _, textScore = cv2.threshold(textmap, LOW_TEXT, 1, 0)
    _, linkScore = cv2.threshold(linkmap, LINK_THRESHOLD, 1, 0)
    combined = np.clip(textScore + linkScore, 0, 1)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(combined.astype(np.uint8), connectivity=4)
    boxes = []
    for k in range(1, count):
        size = stats[k, cv2.CC_STAT_AREA]
        if size < 10:
            continue
        x, y = stats[k, cv2.CC_STAT_LEFT], stats[k, cv2.CC_STAT_TOP]
        w, h = stats[k, cv2.CC_STAT_WIDTH], stats[k, cv2.CC_STAT_HEIGHT]
        # Restrict label/text scans to the component bounding box instead of O(K*W*H).
        label_roi = labels[y:y + h, x:x + w]
        text_roi = textmap[y:y + h, x:x + w]
        component = label_roi == k
        if not np.any(component) or np.max(text_roi[component]) < TEXT_THRESHOLD:
            continue
        niter = int(math.sqrt(size * min(w, h) / (w * h)) * 2)
        sx, ex = max(0, x - niter), min(mapW, x + w + niter + 1)
        sy, ey = max(0, y - niter), min(mapH, y + h + niter + 1)
        segmap = np.zeros((ey - sy, ex - sx), dtype=np.uint8)
        local = labels[sy:ey, sx:ex] == k
        segmap[local] = 255
        link_roi = linkScore[sy:ey, sx:ex]
        text_score_roi = textScore[sy:ey, sx:ex]
        segmap[np.logical_and(link_roi == 1, text_score_roi == 0)] = 0
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1 + niter, 1 + niter))
        segmap = cv2.dilate(segmap, kernel)

        ys, xs = np.where(segmap != 0)
        if xs.size == 0:
            continue
        points = np.column_stack((xs + sx, ys + sy)).astype(np.float32)
        box = cv2.boxPoints(cv2.minAreaRect(points))
        # a nearly square box can come out as a diamond, so use the axis-aligned bounds instead
        side_w, side_h = np.linalg.norm(box[0] - box[1]), np.linalg.norm(box[1] - box[2])
        if abs(1 - max(side_w, side_h) / (min(side_w, side_h) + 1e-5)) <= 0.1:
            l, r = float(points[:, 0].min()), float(points[:, 0].max())
            t, b = float(points[:, 1].min()), float(points[:, 1].max())
            box = np.array([[l, t], [r, t], [r, b], [l, b]], dtype=np.float32)
        boxes.append(np.roll(box, 4 - box.sum(axis=1).argmin(), 0))
    return boxes


def _detect(image):
    x, ratio = _detectorInput(image)
    detector, _recognizer = load()
    scores = _run(detector, x, _inputNames[0] if _inputNames else None)[0]
    boxes = _wordBoxes(scores[:, :, 0], scores[:, :, 1])
    if not boxes:
        return []
    # the score maps are half the input size
    boxes = (np.array(boxes) * (1 / ratio * 2)).astype(np.float32)
    return [box.astype(np.int32).reshape(-1) for box in boxes]


def _groupLines(polys):
    """Merge level word boxes on the same line into [x_min, x_max, y_min, y_max] line boxes, and
    give tilted ones a margin as four corners."""
    horizontal, free, combined, merged = [], [], [], []
    for poly in polys:
        slopeUp = (poly[3] - poly[1]) / np.maximum(10, (poly[2] - poly[0]))
        slopeDown = (poly[5] - poly[7]) / np.maximum(10, (poly[4] - poly[6]))
        if max(abs(slopeUp), abs(slopeDown)) < SLOPE_THS:
            xMax, xMin = max(poly[0::2]), min(poly[0::2])
            yMax, yMin = max(poly[1::2]), min(poly[1::2])
            horizontal.append([xMin, xMax, yMin, yMax, 0.5 * (yMin + yMax), yMax - yMin])
        else:
            height = np.linalg.norm([poly[6] - poly[0], poly[7] - poly[1]])
            width = np.linalg.norm([poly[2] - poly[0], poly[3] - poly[1]])
            margin = int(1.44 * ADD_MARGIN * min(width, height))
            theta13 = abs(np.arctan((poly[1] - poly[5]) / np.maximum(10, (poly[0] - poly[4]))))
            theta24 = abs(np.arctan((poly[3] - poly[7]) / np.maximum(10, (poly[2] - poly[6]))))
            free.append([
                [poly[0] - np.cos(theta13) * margin, poly[1] - np.sin(theta13) * margin],
                [poly[2] + np.cos(theta24) * margin, poly[3] - np.sin(theta24) * margin],
                [poly[4] + np.cos(theta13) * margin, poly[5] + np.sin(theta13) * margin],
                [poly[6] - np.cos(theta24) * margin, poly[7] + np.sin(theta24) * margin],
            ])
    horizontal.sort(key=lambda item: item[4])

    # rows: boxes whose centres are within YCENTER_THS of the row's mean height
    row, rowHeights, rowCentres = [], [], []
    for box in horizontal:
        if row and abs(np.mean(rowCentres) - box[4]) < YCENTER_THS * np.mean(rowHeights):
            rowHeights.append(box[5])
            rowCentres.append(box[4])
            row.append(box)
        else:
            if row:
                combined.append(row)
            rowHeights, rowCentres, row = [box[5]], [box[4]], [box]
    combined.append(row)

    for boxes in combined:
        if len(boxes) == 1:
            box = boxes[0]
            margin = int(ADD_MARGIN * min(box[1] - box[0], box[5]))
            merged.append([box[0] - margin, box[1] + margin, box[2] - margin, box[3] + margin])
            continue
        # within a row, join boxes of similar height that are close together
        groups, group, heights = [], [], []
        for box in sorted(boxes, key=lambda item: item[0]):
            if group and abs(np.mean(heights) - box[5]) < HEIGHT_THS * np.mean(heights) and (box[0] - xMax) < WIDTH_THS * (box[3] - box[2]):
                heights.append(box[5])
                xMax = box[1]
                group.append(box)
            else:
                if group:
                    groups.append(group)
                heights, xMax, group = [box[5]], box[1], [box]
        if group:
            groups.append(group)
        for group in groups:
            xMin, xMax = min(b[0] for b in group), max(b[1] for b in group)
            yMin, yMax = min(b[2] for b in group), max(b[3] for b in group)
            margin = int(ADD_MARGIN * min(xMax - xMin, yMax - yMin))
            merged.append([xMin - margin, xMax + margin, yMin - margin, yMax + margin])
    return merged, free


# Recognition

def _lineImage(grey, box, free):
    """Crop a line, scaled to LINE_HEIGHT. Returns (corners, crop, width/height ratio) or None."""
    if free:
        rect = np.array(box, dtype="float32")
        (tl, tr, br, bl) = rect
        edge = lambda a, b: int(np.sqrt(((a[0] - b[0]) ** 2) + ((a[1] - b[1]) ** 2)))
        width = max(edge(br, bl), edge(tr, tl))
        height = max(edge(tr, br), edge(tl, bl))
        target = np.array([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], dtype="float32")
        crop = cv2.warpPerspective(grey, cv2.getPerspectiveTransform(rect, target), (width, height))
        corners = box
    else:
        maxY, maxX = grey.shape
        xMin, xMax, yMin, yMax = max(0, box[0]), min(box[1], maxX), max(0, box[2]), min(box[3], maxY)
        crop = grey[yMin:yMax, xMin:xMax]
        corners = [[xMin, yMin], [xMax, yMin], [xMax, yMax], [xMin, yMax]]
    height, width = crop.shape[:2]
    if width == 0 or height == 0:
        return None
    ratio = width / height
    if ratio < 1.0:
        ratio = 1.0 / ratio
        size = (LINE_HEIGHT, int(LINE_HEIGHT * ratio))
    else:
        size = (int(LINE_HEIGHT * ratio), LINE_HEIGHT)
    return corners, cv2.resize(crop, size, interpolation=cv2.INTER_LINEAR), ratio


def _raiseContrast(crop):
    high, low = np.percentile(crop, 90), np.percentile(crop, 10)
    if (high - low) / np.maximum(10, high + low) >= ADJUST_CONTRAST:
        return crop
    stretched = (crop.astype(int) - low + 25) * (200. / np.maximum(10, high - low))
    return np.clip(stretched, 0, 255).astype(np.uint8)


def _recognize(crop, inputWidth, raiseContrast=False):
    """Read one line. Returns (text, confidence)."""
    image = Image.fromarray(crop, "L")
    w, h = image.size
    if raiseContrast:
        image = Image.fromarray(_raiseContrast(crop), "L")
    width = min(math.ceil(LINE_HEIGHT * w / float(h)), inputWidth)
    pixels = np.asarray(image.resize((width, LINE_HEIGHT), Image.BICUBIC), dtype=np.float32) / 255
    pixels = (pixels - 0.5) / 0.5
    # pad on the right with copies of the last column
    x = np.empty((1, 1, LINE_HEIGHT, inputWidth), dtype=np.float32)
    x[0, 0, :, :width] = pixels
    x[0, 0, :, width:] = pixels[:, width - 1:width]

    _detector, recognizer = load()
    logits = _run(recognizer, x, _inputNames[1] if _inputNames else None)[0]
    probs = np.exp(logits - logits.max(axis=1, keepdims=True))
    probs /= probs.sum(axis=1, keepdims=True)
    probs /= probs.sum(axis=1, keepdims=True)  # normalised twice so confidences match earlier releases exactly
    best = probs.argmax(axis=1)
    # CTC: drop repeats, then blanks
    keep = np.insert(best[1:] != best[:-1], 0, True) & (best != 0)
    text = "".join(CHARACTERS[i - 1] for i in best[keep])
    confidences = probs.max(axis=1)[best != 0]
    if len(confidences) == 0:
        confidences = np.array([0])
    return text, confidences.prod() ** (2.0 / np.sqrt(len(confidences)))


def readText(image):
    """Read every line of text in an image (numpy array or PIL image, RGB or grey)."""
    color, grey = _toColorAndGrey(image)
    horizontal, free = _groupLines(_detect(color))
    horizontal = [b for b in horizontal if max(b[1] - b[0], b[3] - b[2]) > MIN_SIZE]
    free = [b for b in free if max(max(c[0] for c in b) - min(c[0] for c in b), max(c[1] for c in b) - min(c[1] for c in b)) > MIN_SIZE]

    results = []
    for box, isFree in [(b, False) for b in horizontal] + [(b, True) for b in free]:
        line = _lineImage(grey, box, isFree)
        if line is None:
            continue
        corners, crop, ratio = line
        inputWidth = max(1, math.ceil(ratio)) * LINE_HEIGHT
        text, confidence = _recognize(crop, inputWidth)
        if confidence < CONTRAST_THS:
            retry = _recognize(crop, inputWidth, raiseContrast=True)
            if retry[1] >= confidence:
                text, confidence = retry
        results.append((corners, text, confidence))
    return results
