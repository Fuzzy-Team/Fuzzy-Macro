# Starts at the center of Blue Flower facing north and ends at the center of Bamboo.
# Back along ramp_to_field/blue flower.py, then on along ramp_to_field/bamboo.py.
self.keyboard.tileWalk("a", 28)
self.keyboard.multiTileWalk(["s", "a"], 19.375)
self.keyboard.tileWalk("w", 23.5)
self.keyboard.multiTileWalk(["w", "d"], 31.5)
self.keyboard.tileWalk("d", 10)
