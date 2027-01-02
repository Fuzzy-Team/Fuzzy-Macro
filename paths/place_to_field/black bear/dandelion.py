# Starts at Black Bear facing south and ends in Dandelion, facing north.
for _ in range(4):
    self.keyboard.press(".")
self.keyboard.tileWalk("d", 18)
self.keyboard.multiTileWalk(["w", "d"], 24)
self.keyboard.tileWalk("d", 19)
