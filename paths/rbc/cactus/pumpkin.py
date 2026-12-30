# From Cactus to Pumpkin. The camera starts and ends the way goToField leaves it.
for _ in range(2):
    self.keyboard.press(",")
self.rbcGlide("a")
self.rbcGlide("a", "w")
self.keyboard.tileWalk("w", 16)
self.keyboard.tileWalk("a", 7)
self.rbcGlide("s", "d")
self.keyboard.multiTileWalk(["s", "a"], 3)
self.keyboard.tileWalk("s", 3)
for _ in range(2):
    self.keyboard.press(",")
