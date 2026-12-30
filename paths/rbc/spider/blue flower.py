# From Spider to Blue Flower. The camera starts and ends the way goToField leaves it.
self.keyboard.multiTileWalk(["d", "w"], 20)
self.keyboard.tileWalk("w", 10)
self.keyboard.tileWalk("d", 10)
self.rbcGlide("s")
self.keyboard.tileWalk("s", 20)
self.keyboard.tileWalk("d", 15)
self.keyboard.tileWalk("s", 10)
self.rbcGlide("d")
for _ in range(2):
    self.keyboard.press(".")
