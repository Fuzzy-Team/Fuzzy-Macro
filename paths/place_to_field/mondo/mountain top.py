# Starts where waitWhereGlidesStart() ends facing south and ends at the center of Mountain Top, facing north.
# Back from the glide ledge to the center of Mountain Top.
self.keyboard.tileWalk("a", 9)
self.keyboard.tileWalk("s", 10.5)
for _ in range(4):
    self.keyboard.press(".")
