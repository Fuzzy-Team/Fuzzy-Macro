# Starts at the center of Bamboo facing north and ends at the center of Blue Flower.
# Back along ramp_to_field/bamboo.py, then on along ramp_to_field/blue flower.py.
self.keyboard.tileWalk("a", 10)
self.keyboard.multiTileWalk(["s", "a"], 31.5)
self.keyboard.tileWalk("s", 23.5)
self.keyboard.multiTileWalk(["w", "d"], 19.375)
self.keyboard.tileWalk("d", 28)
