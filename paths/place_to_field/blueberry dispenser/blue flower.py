# Starts at the Blueberry Dispenser facing east and ends in Blue Flower, facing north.
for _ in range(2):
    self.keyboard.press(",")
self.keyboard.multiTileWalk(["w", "a"], 12)
self.keyboard.tileWalk("a", 26)
