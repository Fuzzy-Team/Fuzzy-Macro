# From Rose to Pine Tree. The camera starts and ends the way goToField leaves it.
for _ in range(4):
    self.keyboard.press(".")
self.keyboard.tileWalk("w", 5)
self.keyboard.multiTileWalk(["w", "a"], 20)
self.keyboard.tileWalk("w", 5)
self.keyboard.tileWalk("a", 5)
self.keyboard.multiTileWalk(["s", "d"], 2)
self.rbcGlide("s")
self.keyboard.tileWalk("a", 70)
for _ in range(2):
    self.keyboard.press(",")
