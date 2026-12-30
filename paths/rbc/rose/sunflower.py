# From Rose to Sunflower. The camera starts and ends the way goToField leaves it.
for _ in range(4):
    self.keyboard.press(".")
self.keyboard.tileWalk("w", 5)
self.keyboard.multiTileWalk(["w", "a"], 10)
self.keyboard.tileWalk("w", 5)
self.keyboard.tileWalk("a", 5)
self.keyboard.multiTileWalk(["s", "d"], 2)
self.rbcGlide("d")
self.keyboard.tileWalk("d", 5)
self.rbcGlide("w")
self.keyboard.slowPress("space")
for _ in range(4):
    self.keyboard.press(".")
