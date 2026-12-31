# Starts at the center of Bamboo facing north and ends at the center of Spider.
# Back along ramp_to_field/bamboo.py, then on along ramp_to_field/spider.py.
self.keyboard.tileWalk("a", 10)
self.keyboard.multiTileWalk(["s", "a"], 31.5)
self.keyboard.tileWalk("w", 8)
self.keyboard.multiTileWalk(["w", "a"], 13)
