# From Strawberry to Cactus. The camera starts and ends the way goToField leaves it.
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
self.keyboard.tileWalk("w", 43)
self.keyboard.tileWalk("d", 18)
for _ in range(4):
    self.keyboard.press(".")
