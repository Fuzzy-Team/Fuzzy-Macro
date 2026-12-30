# From Dandelion to Mushroom. The camera starts and ends the way goToField leaves it.
self.rbcGlide("s", "a")
self.rbcGlide("s", "a")
self.rbcGlide("s", "a")
self.keyboard.tileWalk("a", 15)
self.keyboard.tileWalk("s", 10)
self.rbcGlide("w", "d")
self.keyboard.tileWalk("d", 3)
for _ in range(2):
    self.keyboard.press(",")
