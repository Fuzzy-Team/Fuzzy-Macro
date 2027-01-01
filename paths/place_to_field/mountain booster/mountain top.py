# Starts at the Mountain Booster facing south and ends at the center of Mountain Top, facing north.
# Back along collect/mountain_booster.py to the center of Mountain Top.
self.keyboard.tileWalk("a", 29)
self.keyboard.tileWalk("w", 3.5)
for _ in range(4):
    self.keyboard.press(".")
