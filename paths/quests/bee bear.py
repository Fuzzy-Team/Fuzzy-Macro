# Starts at the hive: walk to the bottom of the ramp, then through Dandelion and out of its front gap.
self.walkToRamp()
self.keyboard.multiTileWalk(["s", "a"], 30)
self.keyboard.tileWalk("a", 15)
self.keyboard.tileWalk("w", 4)
# He stands between the countdown board and the Beequip Storage, facing the hives, and only talks from the
# front. Walk past his side, then across in front of him and back, checking for the prompt after each step.
for key in ["a"] * 6 + ["w"] * 4 + ["d"] * 5 + ["s"] + ["a"] * 5:
    sleep(0.3)
    if self.isBesideE(["talk"]):
        break
    self.keyboard.tileWalk(key, 1)
