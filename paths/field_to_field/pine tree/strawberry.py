# Starts at the center of Pine Tree facing north and ends at the center of Strawberry, like cannon_to_field/strawberry.py.
self.keyboard.multiTileWalk(["d", "s"], 33)
self.keyboard.tileWalk("s", 38)
self.keyboard.tileWalk("a", 3.75)
self.keyboard.tileWalk("d", 60)
self.keyboard.tileWalk("s", 1.5)
self.keyboard.tileWalk("a", 5)
self.keyboard.tileWalk("w", 10)
self.keyboard.tileWalk("d", 7.8)
self.keyboard.multiTileWalk(["w", "a"], 7)
self.keyboard.tileWalk("a", 33.25)
self.keyboard.multiTileWalk(["w", "a"], 6.75)
# Back to the camera angle the cannon route leaves for this field.
for _ in range(2):
    self.keyboard.press(",")
