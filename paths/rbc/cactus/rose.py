# From Cactus to Rose. The camera starts and ends the way goToField leaves it.
for _ in range(2):
    self.keyboard.press(",")
self.rbcGlide("s", "a")
self.keyboard.multiTileWalk(["s", "a"], 6)
self.rbcGlide("s")
self.rbcGlide("s")
self.keyboard.tileWalk("s", 14)
self.rbcGlide("w", "d")
self.keyboard.multiTileWalk(["d", "s"], 2)
self.keyboard.tileWalk("d", 12)
self.rbcGlide("d")
for _ in range(4):
    self.keyboard.press(".")
