# From Sunflower to Mushroom. The camera starts and ends the way goToField leaves it.
for _ in range(2):
    self.keyboard.press(".")
self.keyboard.tileWalk("a", 20)
self.rbcGlide("s")
self.keyboard.tileWalk("s", 10)
self.rbcGlide("w", "d")
self.rbcGlide("w", "d")
self.rbcGlide("w", "d")
self.keyboard.tileWalk("d", 5)
