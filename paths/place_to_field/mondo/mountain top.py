# Starts where waitWhereGlidesStart() ends facing south and ends at the center of Mountain Top, facing north.
self.keyboard.tileWalk("s", 8)
self.keyboard.multiTileWalk(["s", "a"], 14)
self.keyboard.tileWalk("a", 5.5)
for _ in range(4):
    self.keyboard.press(".")
