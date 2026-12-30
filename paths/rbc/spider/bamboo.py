# From Spider to Bamboo. The camera starts and ends the way goToField leaves it.
self.keyboard.multiTileWalk(["d", "w"], 20)
self.keyboard.tileWalk("w", 10)
self.keyboard.tileWalk("d", 10)
self.keyboard.tileWalk("s", 10)
self.rbcGlide("d")
self.rbcGlide("d")
for _ in range(2):
    self.keyboard.press(".")
