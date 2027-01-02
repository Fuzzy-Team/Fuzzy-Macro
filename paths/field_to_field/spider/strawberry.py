# Starts at the center of Spider facing north and ends in Strawberry.
self.keyboard.tileWalk("s", 4)
self.keyboard.multiTileWalk(["s", "a"], 10.5)
self.keyboard.tileWalk("w", 0.5)
self.keyboard.tileWalk("a", 35)
self.keyboard.multiTileWalk(["w", "a"], 3)
self.keyboard.multiTileWalk(["w", "d"], 11)
