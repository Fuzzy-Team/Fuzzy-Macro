# From Bamboo to Spider. The camera starts and ends the way goToField leaves it.
self.keyboard.tileWalk("a", 20)
self.keyboard.tileWalk("d", 5)
self.rbcGlide("s")
self.rbcGlide("s")
self.rbcGlide("s")
self.keyboard.multiTileWalk(["s", "a"], 15)
self.keyboard.tileWalk("s", 10)
self.keyboard.tileWalk("a", 5)
self.rbcGlide("w", "d")
for _ in range(2):
    self.keyboard.press(",")
