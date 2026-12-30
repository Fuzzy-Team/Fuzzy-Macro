# From Spider to Mushroom. The camera starts and ends the way goToField leaves it.
self.keyboard.multiTileWalk(["a", "w"], 20)
self.keyboard.tileWalk("a", 10)
self.keyboard.tileWalk("w", 10)
self.keyboard.multiTileWalk(["s", "d"], 1)
self.rbcGlide("s")
self.rbcGlide("s")
self.keyboard.tileWalk("s", 13)
