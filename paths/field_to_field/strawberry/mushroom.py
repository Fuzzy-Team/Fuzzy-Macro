# Starts at the center of Strawberry facing north and ends at the center of Mushroom.
# Across Spider first: the big strawberry between the two fields blocks the way straight down.
self.keyboard.multiTileWalk(["s", "d"], 2.75)
self.keyboard.tileWalk("d", 37.5)
self.keyboard.multiTileWalk(["s", "d"], 4.25)
self.keyboard.tileWalk("s", 36)
self.keyboard.multiTileWalk(["w", "a"], 15.5)
self.keyboard.tileWalk("a", 7)
