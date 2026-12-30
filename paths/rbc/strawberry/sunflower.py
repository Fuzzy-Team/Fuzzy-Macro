# From Strawberry to Sunflower. The camera starts and ends the way goToField leaves it.
for _ in range(2):
    self.keyboard.press(".")
self.rbcGlide("s", "a")
self.keyboard.tileWalk("s", 9)
self.keyboard.tileWalk("a", 9)
self.keyboard.keyDown("space")
self.keyboard.keyDown("s")
sleep(0.5)
self.keyboard.keyUp("space")
self.keyboard.keyUp("s")
self.keyboard.multiTileWalk(["s", "d"], 5)
self.rbcGlide("s")
sleep(0.5)
self.keyboard.keyDown("space")
sleep(0.02)
self.keyboard.keyUp("space")
for _ in range(2):
    self.keyboard.press(",")
