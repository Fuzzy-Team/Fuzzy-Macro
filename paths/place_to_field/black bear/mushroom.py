# Starts at Black Bear facing south and ends in Mushroom, facing north.
for _ in range(4):
    self.keyboard.press(".")
self.keyboard.multiTileWalk(["w", "d"], 31)
self.keyboard.tileWalk("w", 8)
self.keyboard.multiTileWalk(["w", "d"], 25)
