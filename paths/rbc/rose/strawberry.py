# From Rose to Strawberry. The camera starts and ends the way goToField leaves it.
for _ in range(4):
    self.keyboard.press(".")
self.keyboard.tileWalk("w", 5)
self.keyboard.multiTileWalk(["w", "a"], 10)
self.keyboard.tileWalk("w", 5)
self.keyboard.tileWalk("a", 5)
self.keyboard.tileWalk("d", 20)
self.keyboard.tileWalk("w", 2)
self.keyboard.tileWalk("a", 15)
self.rbcGlide("w", "a")
sleep(1)
for _ in range(4):
    self.keyboard.press(".")
self.keyboard.multiTileWalk(["w", "d"], 10)
self.keyboard.tileWalk("w", 10)
