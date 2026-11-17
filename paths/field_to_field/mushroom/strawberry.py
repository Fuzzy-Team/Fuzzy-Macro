# Starts at the center of Mushroom facing north and ends at the center of Strawberry, like cannon_to_field/strawberry.py.
self.keyboard.tileWalk("s", 31.5)
self.keyboard.multiTileWalk(["w", "d"], 31.5)
self.keyboard.tileWalk("w", 31)
self.keyboard.multiTileWalk(["w", "a"], 7)
self.keyboard.tileWalk("a", 33.25)
self.keyboard.multiTileWalk(["w", "a"], 6.75)
# Back to the camera angle the cannon route leaves for this field.
for _ in range(2):
    self.keyboard.press(",")
