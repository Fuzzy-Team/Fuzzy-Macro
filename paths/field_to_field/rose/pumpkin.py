# Starts at the center of Rose facing north and ends at the center of Pumpkin, like cannon_to_field/pumpkin.py.
# Rose's route is walked with the camera turned back, so turn it for the walk and turn it again afterwards.
for _ in range(4):
    self.keyboard.press(",")
self.keyboard.tileWalk("s", 49)
self.keyboard.tileWalk("a", 16)
self.keyboard.tileWalk("w", 1)
self.keyboard.multiTileWalk(["s", "d"], 15)
self.keyboard.tileWalk("a", 14)
for _ in range(4):
    self.keyboard.press(".")
self.keyboard.multiTileWalk(["d", "w"], 18)
self.keyboard.tileWalk("w", 10)
