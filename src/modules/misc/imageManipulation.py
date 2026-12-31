import math
import numpy as np
import cv2
import os
import sys
from functools import lru_cache
from PIL import Image


class ImageHash:
    """Average hash of an image. `a - b` is the number of differing bits."""

    def __init__(self, bits):
        self.bits = bits

    def __sub__(self, other):
        return int(np.count_nonzero(self.bits != other.bits))

    def __eq__(self, other):
        return isinstance(other, ImageHash) and np.array_equal(self.bits, other.bits)

    def __hash__(self):
        return hash(self.bits.tobytes())


#same algorithm as imagehash.average_hash: shrink to 8x8 grayscale and compare each pixel to the mean
def average_hash(img):
    pixels = np.asarray(img.convert("L").resize((8, 8), Image.LANCZOS))
    return ImageHash(pixels > pixels.mean())

def pillowToCv2(img):
    return cv2.cvtColor(np.array(img), cv2.COLOR_BGR2RGB)

#resize the image based on the user's screen coordinates
#cached, so callers share the returned array and must not modify it in place
#a missing image is cached too (as None), so items that only have an OCR lookup don't rescan the folder every call
def adjustImage(folder, imageName, display_type, scale=1.0):
    try:
        scale = float(1.0 if scale is None else scale)
    except (TypeError, ValueError):
        scale = 1.0
    if not math.isfinite(scale) or scale <= 0:
        scale = 1.0
    scale = round(scale, 4)
    img = _loadImage(folder, imageName, display_type, scale)
    if img is None:
        raise FileNotFoundError(f"Could not find the image named {imageName} in {folder}")
    return img

@lru_cache(maxsize=None)
def _loadImage(folder, imageName, display_type, scale=1.0):
    #get a list of all images and find the name of the one that matches
    #images are named itemname-<display type> (retina, built-in or windows); use the file for this display type, else any
    found = {}
    for x in os.listdir(folder):
        if not "-" in x: continue
        name, res = x.split(".")[0].split("-",1)
        if name == imageName:
            found[res] = x
    #"windows" files are 1x crops from Windows screenshots, which only Windows may use
    windows = found.pop("windows", None)
    if windows and sys.platform == "win32":
        with Image.open(f"{folder}/{windows}") as img:
            base = pillowToCv2(img)
            if scale == 1.0:
                return base
            width, height = img.size
            interp = cv2.INTER_LINEAR if scale > 1.0 else cv2.INTER_AREA
            return cv2.resize(base, (max(1, int(round(width * scale))), max(1, int(round(height * scale)))), interpolation=interp)
    if not found:
        return None
    res, x = (display_type, found[display_type]) if display_type in found else next(iter(found.items()))
    with Image.open(f"{folder}/{x}") as img:
        width, height = img.size
        #retina has 2x more, built-in is 1x
        if display_type == res:
            scaling = 1
        elif display_type == "built-in": #screen is built-in but image is retina
            scaling = 2
        else: #screen is retina but image is built-in
            scaling = 0.5
        if scale == 1.0:
            img = img.resize((int(width/scaling), int(height/scaling)))
            return pillowToCv2(img)
        factor = scale / scaling
        base = pillowToCv2(img)
        interp = cv2.INTER_LINEAR if factor > 1.0 else cv2.INTER_AREA
        return cv2.resize(base, (max(1, int(round(width * factor))), max(1, int(round(height * factor)))), interpolation=interp)