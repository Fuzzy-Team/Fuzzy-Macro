# From Pumpkin to Cactus. The camera starts and ends the way goToField leaves it.
for _ in range(2):
    self.keyboard.press(".")
self.rbcGlide("w")
self.keyboard.tileWalk("w", 10)
self.keyboard.multiTileWalk(["s", "d"], 1)
self.keyboard.tileWalk("d", 20)
self.rbcGlide("s")
self.keyboard.multiTileWalk(["s", "d"], 3)
for _ in range(2):
    self.keyboard.press(".")
