# From Spider to Strawberry. The camera starts and ends the way goToField leaves it.
self.keyboard.multiTileWalk(["a", "w"], 20)
self.keyboard.tileWalk("a", 10)
self.keyboard.tileWalk("w", 10)
self.keyboard.keyDown("a")
self.keyboard.keyDown("space")
sleep(0.3)
self.keyboard.keyUp("a")
self.keyboard.keyUp("space")
self.keyboard.tileWalk("a", 10)
self.keyboard.tileWalk("d", 5)
self.rbcGlide("s", "a")
for _ in range(2):
    self.keyboard.press(",")
