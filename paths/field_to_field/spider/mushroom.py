# Starts at the center of Spider facing north and ends at the center of Mushroom, like cannon_to_field/mushroom.py.
self.keyboard.multiTileWalk(["d", "s"], 13)
self.keyboard.tileWalk("s", 31)
self.keyboard.multiTileWalk(["s", "a"], 31.5)
self.keyboard.tileWalk("w", 31.5)
