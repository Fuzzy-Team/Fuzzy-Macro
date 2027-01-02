# Starts at the center of Mountain Top facing north and ends where the glides of paths/place_to_field/mondo start, facing south.
# Line up against the boulder and the wall west of it, then go out through the gap between them.
self.keyboard.tileWalk("a", 5)
self.keyboard.tileWalk("s", 18)
self.keyboard.tileWalk("w", 1)
self.keyboard.tileWalk("a", 15)
self.keyboard.tileWalk("s", 3.5)
for _ in range(4):
    self.keyboard.press(".")
