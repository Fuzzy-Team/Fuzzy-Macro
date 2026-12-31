# Starts at the foot of the hive ramp. Walk back and left around the fields, turn left, then forward and right to Brown Bear.
self.keyboard.multiTileWalk(["s", "a"], 44.75)
self.keyboard.tileWalk("a", 42.5)
self.keyboard.tileWalk("s", 8.5)
self.keyboard.tileWalk("a", 22.5)
for _ in range(2):
    self.keyboard.press(",")
self.keyboard.tileWalk("w", 40)
self.keyboard.tileWalk("s", 1.2)
self.keyboard.tileWalk("d", 15)
