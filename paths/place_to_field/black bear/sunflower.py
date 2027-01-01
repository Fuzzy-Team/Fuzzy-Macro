# Starts at Black Bear facing south and ends at the center of Sunflower, facing north.
# East past the Special Sprout Summoner, then north into Sunflower.
self.keyboard.tileWalk("a", 10)
self.keyboard.tileWalk("s", 31.5)
for _ in range(4):
    self.keyboard.press(".")
