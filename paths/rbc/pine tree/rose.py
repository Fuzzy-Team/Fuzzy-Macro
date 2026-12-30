# From Pine Tree to Rose. The camera starts and ends the way goToField leaves it.
self.rbcGlide("w", "a")
self.keyboard.tileWalk("w", 10)
self.keyboard.tileWalk("a", 10)
self.rbcGlide("s", "d")
self.rbcGlide("s")
self.rbcGlide("s")
self.keyboard.tileWalk("s", 10)
self.rbcGlide("s")
sleep(2)
for _ in range(2):
    self.keyboard.press(",")
