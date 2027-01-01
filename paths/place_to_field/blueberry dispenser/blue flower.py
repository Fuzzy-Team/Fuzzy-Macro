# Starts at the Blueberry Dispenser facing east and ends at the center of Blue Flower, facing north.
# Back out through the Blue HQ doorway along collect/blueberry_dispenser.py, then west into Blue Flower.
self.keyboard.multiTileWalk(["a", "s"], 13.5)
self.keyboard.tileWalk("s", 26.5)
for _ in range(2):
    self.keyboard.press(",")
