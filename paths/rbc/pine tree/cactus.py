# From Pine Tree to Cactus. The camera starts and ends the way goToField leaves it.
self.rbcGlide("w", "a")
self.keyboard.tileWalk("w", 10)
self.keyboard.tileWalk("a", 10)
self.rbcGlide("s", "d")
self.rbcGlide("s", "d")
self.rbcGlide("s", "d")
self.keyboard.tileWalk("d", 38)
self.keyboard.tileWalk("s", 15)
self.keyboard.tileWalk("a", 15)
for _ in range(4):
    self.keyboard.press(".")
