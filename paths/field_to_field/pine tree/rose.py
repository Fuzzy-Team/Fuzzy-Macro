# Starts at the center of Pine Tree facing north and ends at the center of Rose, like cannon_to_field/rose.py.
self.keyboard.multiTileWalk(["d", "s"], 33)
# Rose's route is walked with the camera turned back.
for _ in range(4):
    self.keyboard.press(",")
self.keyboard.tileWalk("d", 14)
self.keyboard.multiTileWalk(["w", "a"], 15)
self.keyboard.tileWalk("s", 1)
self.keyboard.tileWalk("d", 16)
self.keyboard.tileWalk("w", 49)
for _ in range(2):
    self.keyboard.press(".")
