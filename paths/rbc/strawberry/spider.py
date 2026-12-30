# From Strawberry to Spider. The camera starts and ends the way goToField leaves it.
for _ in range(2):
    self.keyboard.press(".")
self.keyboard.tileWalk("w", 5)
self.keyboard.multiTileWalk(["w", "d"], 18)
self.keyboard.tileWalk("d", 5)
self.keyboard.keyDown("space")
self.keyboard.keyDown("d")
sleep(2.5)
self.keyboard.keyUp("space")
self.keyboard.keyUp("d")
self.keyboard.tileWalk("d", 3)
self.keyboard.tileWalk("s", 13)
