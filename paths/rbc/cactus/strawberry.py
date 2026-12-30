# From Cactus to Strawberry. The camera starts and ends the way goToField leaves it.
for _ in range(2):
    self.keyboard.press(",")
self.keyboard.tileWalk("w", 20)
self.keyboard.tileWalk("s", 6)
self.keyboard.tileWalk("d", 18)
self.keyboard.tileWalk("a", 5)
self.keyboard.multiTileWalk(["w", "a"], 10)
self.keyboard.multiTileWalk(["s", "d"], 15)
for _ in range(4):
    self.keyboard.press(".")
