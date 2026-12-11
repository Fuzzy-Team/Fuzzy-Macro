# Starts at the center of Rose facing north and ends at the center of Pumpkin, like cannon_to_field/pumpkin.py.
self.keyboard.tileWalk("w", 49)
self.keyboard.tileWalk("d", 16)
self.keyboard.tileWalk("s", 1)
self.keyboard.multiTileWalk(["w", "a"], 15)
self.keyboard.tileWalk("d", 14)
self.keyboard.multiTileWalk(["d", "w"], 18)
self.keyboard.tileWalk("w", 10)
