# Starts at Black Bear facing south and ends at the center of Dandelion, facing north.
# To the foot of the ramp, then along ramp_to_field/dandelion.py.
self.keyboard.tileWalk("a", 14.5)
self.keyboard.tileWalk("w", 10.5)
self.keyboard.multiTileWalk(["s", "a"], 39)
self.keyboard.tileWalk("a", 14)
for _ in range(4):
    self.keyboard.press(".")
