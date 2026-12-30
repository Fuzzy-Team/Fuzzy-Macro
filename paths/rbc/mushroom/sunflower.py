# From Mushroom to Sunflower. The camera starts and ends the way goToField leaves it.
self.keyboard.multiTileWalk(["a", "w"], 20)
self.keyboard.tileWalk("a", 10)
self.keyboard.tileWalk("w", 10)
self.keyboard.multiTileWalk(["s", "d"], 1)
self.rbcGlide("s")
self.keyboard.tileWalk("s", 8)
self.rbcGlide("a", "s")
self.keyboard.multiTileWalk(["w", "a"], 4)
self.keyboard.tileWalk("w", 2)
for _ in range(2):
    self.keyboard.press(",")
