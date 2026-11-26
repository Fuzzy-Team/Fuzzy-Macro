# Starts at the center of Pine Tree facing north and ends at the center of Rose, like cannon_to_field/rose.py.
self.keyboard.multiTileWalk(["d", "s"], 33)
self.keyboard.tileWalk("a", 14)
self.keyboard.multiTileWalk(["s", "d"], 15)
self.keyboard.tileWalk("w", 1)
self.keyboard.tileWalk("a", 16)
self.keyboard.tileWalk("s", 49)
# Back to the camera angle the cannon route leaves for this field.
for _ in range(2):
    self.keyboard.press(",")
