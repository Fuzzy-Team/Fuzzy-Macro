# From Clover to Blue Flower. The camera starts and ends the way goToField leaves it.
self.keyboard.tileWalk("a", 25)
self.keyboard.tileWalk("d", 15)
self.keyboard.tileWalk("s", 25)
self.keyboard.multiTileWalk(["w", "a"], 12)
for _ in range(2):
    self.keyboard.press(",")
