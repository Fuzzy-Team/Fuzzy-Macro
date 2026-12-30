# From Pine Tree to Pumpkin. The camera starts and ends the way goToField leaves it.
self.rbcGlide("w", "a")
self.keyboard.tileWalk("w", 10)
self.keyboard.tileWalk("a", 10)
self.rbcGlide("s", "d")
self.rbcGlide("s", "d")
self.rbcGlide("d")
self.rbcGlide("d")
self.keyboard.multiTileWalk(["w", "a"], 5)
