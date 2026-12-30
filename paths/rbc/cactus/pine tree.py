# From Cactus to Pine Tree. The camera starts and ends the way goToField leaves it.
for _ in range(2):
    self.keyboard.press(",")
self.rbcGlide("s", "a")
self.rbcGlide("s", "a")
self.rbcGlide("s", "a")
self.keyboard.multiTileWalk(["s", "a"], 14)
self.keyboard.tileWalk("s", 6)
self.rbcGlide("w", "d")
self.keyboard.tileWalk("d", 5)
for _ in range(2):
    self.keyboard.press(",")
