# Starts at the center of Spider facing north and ends at the center of Bamboo.
# Back along ramp_to_field/spider.py, then on along ramp_to_field/bamboo.py.
self.keyboard.multiTileWalk(["s", "d"], 13)
self.keyboard.tileWalk("s", 8)
self.keyboard.multiTileWalk(["w", "d"], 31.5)
self.keyboard.tileWalk("d", 10)
