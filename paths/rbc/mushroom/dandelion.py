# From Mushroom to Dandelion. The camera starts and ends the way goToField leaves it.
self.keyboard.multiTileWalk(["d", "w"], 20)
self.keyboard.tileWalk("d", 10)
self.keyboard.tileWalk("w", 10)
self.keyboard.multiTileWalk(["s", "a"], 1)
self.rbcGlide("s")
self.rbcGlide("s")
self.keyboard.tileWalk("s", 8)
for _ in range(2):
    self.keyboard.press(".")
