# Starts at the center of Strawberry facing north and ends at the center of Bamboo.
# Back along ramp_to_field/strawberry.py, then on along ramp_to_field/bamboo.py.
self.keyboard.multiTileWalk(["s", "d"], 6.75)
self.keyboard.tileWalk("d", 33.25)
self.keyboard.multiTileWalk(["s", "d"], 7)
self.keyboard.tileWalk("s", 7.5)
self.keyboard.multiTileWalk(["w", "d"], 31.5)
self.keyboard.tileWalk("d", 10)
