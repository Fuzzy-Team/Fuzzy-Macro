# Starts at Black Bear facing south and ends in Sunflower, facing north.
for _ in range(4):
    self.keyboard.press(".")
self.keyboard.multiTileWalk(["w", "d"], 13)
self.keyboard.tileWalk("w", 19)
