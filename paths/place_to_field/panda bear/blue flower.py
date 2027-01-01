# Starts at Panda Bear facing east and ends at the center of Blue Flower, facing north.
# Off the front of the platform, then east into Blue Flower.
self.keyboard.tileWalk("d", 10)
self.keyboard.tileWalk("w", 10.5)
for _ in range(2):
    self.keyboard.press(",")
