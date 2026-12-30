# From Sunflower to Dandelion. The camera starts and ends the way goToField leaves it.
for _ in range(2):
    self.keyboard.press(".")
self.keyboard.tileWalk("a", 20)
self.rbcGlide("s")
self.keyboard.tileWalk("s", 10)
self.rbcGlide("w", "d")
self.rbcGlide("w", "d")
self.rbcGlide("d")
self.rbcGlide("d", "s")
self.keyboard.multiTileWalk(["s", "d"], 10)
for _ in range(2):
    self.keyboard.press(".")
