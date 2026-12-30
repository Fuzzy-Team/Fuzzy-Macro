"""Save screenshots of a Robo Bear Challenge you play by hand. It never clicks or presses anything.

Start it with Fuzzy's Python, go back to Roblox and play one challenge: talk to Robo Bear, pick the quest, bees and
upgrades, play a round, open his shop, then quit and take the rewards. Press Ctrl+C here when you are done.
Each picture is saved with what Fuzzy read from it, so a wrong read is easy to find. While a round is running, plain
full-size pictures for training the mob detector are also saved in the "frames" folder.
"""

import argparse
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

# Text that marks a prompt, the shop or the rewards
WANTED = ("yes", "shop", "purchase", "buy", "drive", "claim", "keep", "reward", "complete", "failed")
SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))


def different(before, after):
    """Whether two small gray pictures differ by more than the camera or a counter moving a little."""
    import numpy as np

    return before is None or before.shape != after.shape or np.abs(before.astype(int) - after.astype(int)).mean() > 4


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default=str(Path.home() / "fuzzy-rbc-captures"), help="folder for the pictures")
    parser.add_argument("--every", type=float, default=1.0, help="seconds between looks at the screen")
    parser.add_argument("--frames", type=float, default=2.0,
                        help="seconds between training pictures during a round, 0 for none")
    args = parser.parse_args()
    folder = Path(args.out).expanduser().resolve() / time.strftime("%Y-%m-%d_%H-%M-%S")
    (folder / "frames").mkdir(parents=True)
    os.chdir(SRC)

    import cv2
    import modules.rbc_rules as rules
    from modules.macro.rbc import RoboBearMixin
    from modules.screen.robloxWindow import RobloxWindowBounds
    from modules.screen.screenshot import mssScreenshotNP

    window = RobloxWindowBounds()
    reader = RoboBearMixin()
    reader.robloxWindow = window
    reader.convertCyrillic = lambda text: text
    reader.checkPauseAndWait = lambda: False

    print(f"Saving to {folder}\nPlay your challenge now. Press Ctrl+C here to finish.")
    last, lastStatus, lastWords, saved, lastSave = None, None, set(), 0, 0
    frames, lastFrame = 0, 0
    try:
        while True:
            time.sleep(min(args.every, args.frames or args.every))
            window.setRobloxWindowBounds(setYOffset=False)
            image = cv2.cvtColor(mssScreenshotNP(window.mx, window.my, window.mw, window.mh), cv2.COLOR_BGRA2BGR)
            small = cv2.cvtColor(cv2.resize(image, (96, 54), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
            panel = reader.readRoundPanel()
            status = panel.status if panel else None
            if panel is not None and args.frames and time.time() - lastFrame >= args.frames:
                lastFrame = time.time()
                frames += 1
                # JPEG, as full-size PNGs would take about a gigabyte per round
                cv2.imwrite(str(folder / "frames" / f"{frames:05d}.jpg"), image, [cv2.IMWRITE_JPEG_QUALITY, 95])
            middle = [line.text for line in reader._rbcMiddle()]
            words = {word for word in WANTED if any(word in rules.compact(text) for text in middle)}
            # During a round the picture always moves, so then only a new prompt or status is worth a picture at once
            news = status != lastStatus or words - lastWords
            lastStatus, lastWords = status, words
            if not news and (not different(last, small) or (panel is not None and time.time() - lastSave < 10)):
                continue
            last, lastSave = small, time.time()
            saved += 1
            name = f"{saved:04d}"
            cv2.imwrite(str(folder / f"{name}.png"), image)
            screen = reader.readChallengeWindow()
            shown = dict(vars(panel)) if isinstance(panel, SimpleNamespace) else None
            (folder / f"{name}.txt").write_text(
                f"window: {window.mw}x{window.mh} at {window.multi}x\nchallenge window: {screen}\nround panel: {shown}\n"
                "text in the middle:\n" + "\n".join(middle) + "\n",
                encoding="utf-8")
            print(f"{name}: {screen.state if screen else 'round panel' if panel else 'other'}")
    except KeyboardInterrupt:
        print(f"\nSaved {saved} screen pictures and {frames} training pictures in {folder}")


if __name__ == "__main__":
    main()
