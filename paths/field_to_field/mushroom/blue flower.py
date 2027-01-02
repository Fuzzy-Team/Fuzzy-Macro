# Starts at the center of Mushroom facing north and ends in Blue Flower.
self.keyboard.multiTileWalk(["s", "a"], 2)
self.keyboard.multiTileWalk(["s", "d"], 23.5)
self.keyboard.tileWalk("d", 6)
self.keyboard.multiTileWalk(["w", "d"], 30.5)
self.keyboard.tileWalk("a", 5.5)
self.keyboard.tileWalk("d", 23)
