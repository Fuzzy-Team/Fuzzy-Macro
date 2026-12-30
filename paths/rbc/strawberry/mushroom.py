# From Strawberry to Mushroom. The camera starts and ends the way goToField leaves it.
for _ in range(2):
    self.keyboard.press(".")
self.keyboard.tileWalk("w", 5)
self.keyboard.multiTileWalk(["w", "d"], 18)
self.keyboard.tileWalk("d", 5)
self.keyboard.multiTileWalk(["s", "a"], 1)
self.rbcGlide("s")
self.rbcGlide("s")
self.keyboard.tileWalk("s", 5)
self.keyboard.tileWalk("w", 3)
self.keyboard.multiTileWalk(["w", "a"], 7)
self.rbcGlide("s", "d")
