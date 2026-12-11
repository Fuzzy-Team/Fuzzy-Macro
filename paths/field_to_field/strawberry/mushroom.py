# Starts at the center of Strawberry facing north and ends at the center of Mushroom, like cannon_to_field/mushroom.py.
self.keyboard.multiTileWalk(["s", "d"], 6.75)
self.keyboard.tileWalk("d", 33.25)
self.keyboard.multiTileWalk(["s", "d"], 7)
self.keyboard.tileWalk("s", 31)
self.keyboard.multiTileWalk(["s", "a"], 31.5)
self.keyboard.tileWalk("w", 31.5)
