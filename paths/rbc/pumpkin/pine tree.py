# From Pumpkin to Pine Tree. The camera starts and ends the way goToField leaves it.
for _ in range(2):
    self.keyboard.press(".")
self.keyboard.tileWalk("a", 15)
self.rbcGlide("s")
self.rbcGlide("s")
self.rbcGlide("s")
self.keyboard.tileWalk("s", 10)
self.keyboard.tileWalk("a", 10)
self.rbcGlide("w", "d")
self.keyboard.tileWalk("d", 5)
for _ in range(2):
    self.keyboard.press(",")
