# From Strawberry to Rose. The camera starts and ends the way goToField leaves it.
for _ in range(2):
    self.keyboard.press(".")
self.rbcGlide("s", "a")
self.keyboard.tileWalk("s", 9)
self.keyboard.tileWalk("a", 9)
self.keyboard.keyDown("space")
self.keyboard.keyDown("s")
sleep(0.4)
self.keyboard.keyUp("space")
self.keyboard.keyUp("s")
self.keyboard.tileWalk("a", 10)
self.keyboard.tileWalk("s", 6)
self.rbcGlide("s")
self.keyboard.tileWalk("a", 4)
self.keyboard.multiTileWalk(["w", "a"], 10)
self.keyboard.tileWalk("a", 5)
for _ in range(2):
    self.keyboard.press(",")
