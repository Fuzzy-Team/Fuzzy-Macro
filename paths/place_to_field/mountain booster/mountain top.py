# Starts at the Mountain Booster facing south and ends at the center of Mountain Top, facing north.
# back the way the collect path came in
self.keyboard.tileWalk("a", 29)
self.keyboard.tileWalk("w", 5)
for _ in range(4):
    self.keyboard.press(".")
