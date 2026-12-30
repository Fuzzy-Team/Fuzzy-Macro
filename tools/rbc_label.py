"""Label pictures for the Robo Bear Challenge detector. A model only suggests boxes; each one is checked before use.

The pictures folder holds .jpg or .png files, such as the "frames" folder of tests/rbc_capture.py. Keep it outside
the repository. Labels are YOLO text files, so common labelling apps can open them (classes are in classes.txt).

  propose PICTURES --model M.onnx   suggest boxes, written to PICTURES/proposals with drawn copies in PICTURES/preview
  preview PICTURES                  redraw after editing the text files
  accept PICTURES NAME...|--all     move checked files to PICTURES/labels (an empty file means nothing is there)
  build PICTURES... --out DIR       make a training set from checked pictures only

Needs numpy, OpenCV and, for propose, onnxruntime. It does not train. New models start from the stock YOLO26
weights Fuzzy's other models use, never from a model that only made suggestions.
"""

import argparse
import ast
import random
import shutil
import sys
from pathlib import Path

import cv2
import numpy as np

CLASSES = ("cogmower", "smiley", "sprinkler", "target_neon", "target_orange")
REPO = Path(__file__).resolve().parents[1]


def pictures(folder):
    return sorted(path for path in folder.iterdir() if path.suffix.lower() in (".jpg", ".jpeg", ".png"))


def letterbox(image, size):
    """The image scaled into a gray square, with the scale and the left and top margins."""
    scale = size / max(image.shape[:2])
    width, height = round(image.shape[1] * scale), round(image.shape[0] * scale)
    left, top = (size - width) // 2, (size - height) // 2
    square = np.full((size, size, 3), 114, np.uint8)
    square[top:top + height, left:left + width] = cv2.resize(image, (width, height))
    return square, scale, left, top


def decode(output, names, scale, left, top, width, height, threshold):
    """(class name, x, y, w, h) boxes, as fractions of the picture, from a (4 + classes, boxes) output."""
    scores = output[4:]
    best, confidence = scores.argmax(0), scores.max(0)
    keep = confidence >= threshold
    boxes, best, confidence = output[:4, keep].T, best[keep], confidence[keep]
    result = []
    for index in sorted(set(best.tolist())):
        of = np.flatnonzero(best == index)
        corners = [[float(x - w / 2), float(y - h / 2), float(w), float(h)] for x, y, w, h in boxes[of]]
        for chosen in np.array(cv2.dnn.NMSBoxes(corners, confidence[of].tolist(), threshold, 0.5)).ravel():
            x, y, w, h = corners[int(chosen)]
            x1, y1 = max(0.0, (x - left) / scale), max(0.0, (y - top) / scale)
            x2, y2 = min(width, (x + w - left) / scale), min(height, (y + h - top) / scale)
            if x2 > x1 and y2 > y1:
                result.append((names[index].lower(), (x1 + x2) / 2 / width, (y1 + y2) / 2 / height,
                               (x2 - x1) / width, (y2 - y1) / height))
    return result


def draw(folder, path, label):
    image = cv2.imread(str(path))
    height, width = image.shape[:2]
    for line in label.read_text().split("\n"):
        if not line.strip():
            continue
        index, x, y, w, h = line.split()
        x, y, w, h = float(x) * width, float(y) * height, float(w) * width, float(h) * height
        corner = int(x - w / 2), int(y - h / 2)
        cv2.rectangle(image, corner, (int(x + w / 2), int(y + h / 2)), (255, 0, 255), 2)
        cv2.putText(image, CLASSES[int(index)], (corner[0], max(20, corner[1] - 5)), cv2.FONT_HERSHEY_SIMPLEX, 0.8,
                    (255, 0, 255), 2)
    cv2.imwrite(str(folder / "preview" / f"{path.stem}.jpg"), image)


def propose(folder, model, threshold):
    import onnxruntime

    session = onnxruntime.InferenceSession(str(model), providers=["CPUExecutionProvider"])
    names = ast.literal_eval(session.get_modelmeta().custom_metadata_map["names"])
    size = session.get_inputs()[0].shape[2]
    for name in ("proposals", "preview", "labels"):
        (folder / name).mkdir(exist_ok=True)
    (folder / "classes.txt").write_text("\n".join(CLASSES) + "\n")
    for path in pictures(folder):
        if (folder / "labels" / f"{path.stem}.txt").exists():
            continue  # already checked
        image = cv2.imread(str(path))
        square, scale, left, top = letterbox(image, size)
        blob = cv2.cvtColor(square, cv2.COLOR_BGR2RGB).transpose(2, 0, 1)[None].astype(np.float32) / 255
        output = session.run(None, {session.get_inputs()[0].name: blob})[0][0]
        boxes = decode(output, names, scale, left, top, image.shape[1], image.shape[0], threshold)
        label = folder / "proposals" / f"{path.stem}.txt"
        label.write_text("".join(f"{CLASSES.index(name)} {x:.6f} {y:.6f} {w:.6f} {h:.6f}\n"
                                 for name, x, y, w, h in boxes if name in CLASSES))
        draw(folder, path, label)
        print(f"{path.name}: {len(boxes)} suggested")


def build(folders, out, seed=0):
    """Copy checked pictures into images/ and labels/, about 9:1."""
    checked = [(folder, path) for folder in folders for path in pictures(folder)
               if (folder / "labels" / f"{path.stem}.txt").exists()]
    # Frames seconds apart look alike, so whole runs of 30 go to one side
    groups = sorted({(str(folder), number // 30) for number, (folder, _) in enumerate(checked)})
    held = set(random.Random(seed).sample(groups, max(1, len(groups) // 10))) if len(groups) > 1 else set()
    for number, (folder, path) in enumerate(checked):
        split = "val" if (str(folder), number // 30) in held else "train"
        name = f"{number:06d}"
        for kind, source, suffix in (("images", path, path.suffix.lower()),
                                     ("labels", folder / "labels" / f"{path.stem}.txt", ".txt")):
            (out / kind / split).mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, out / kind / split / (name + suffix))
    (out / "data.yaml").write_text("path: .\ntrain: images/train\nval: images/val\nnames:\n"
                                   + "".join(f"  {index}: {name}\n" for index, name in enumerate(CLASSES)))
    print(f"{len(checked)} checked pictures in {out}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("propose", "preview", "accept", "build"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("names", nargs="*", help="pictures to accept, or more folders to build from")
    parser.add_argument("--model", type=Path)
    parser.add_argument("--threshold", type=float, default=0.25)
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    folder = args.folder.expanduser().resolve()
    for place in [folder] + ([args.out.expanduser().resolve()] if args.out else []):
        if place == REPO or REPO in place.parents:
            sys.exit("Keep pictures and training sets outside the repository")

    if args.command == "propose":
        if not args.model:
            sys.exit("propose needs --model")
        propose(folder, args.model, args.threshold)
    elif args.command == "preview":
        for path in pictures(folder):
            label = folder / "labels" / f"{path.stem}.txt"
            if not label.exists():
                label = folder / "proposals" / f"{path.stem}.txt"
            if label.exists():
                draw(folder, path, label)
    elif args.command == "accept":
        names = [path.stem for path in (folder / "proposals").glob("*.txt")] if args.all else \
            [Path(name).stem for name in args.names]
        for name in names:
            (folder / "proposals" / f"{name}.txt").replace(folder / "labels" / f"{name}.txt")
        print(f"{len(names)} accepted")
    else:
        if not args.out:
            sys.exit("build needs --out")
        build([folder] + [Path(name).expanduser().resolve() for name in args.names],
              args.out.expanduser().resolve())


if __name__ == "__main__":
    main()
