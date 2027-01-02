# Starts at the foot of the hive ramp. Walk beside the ramp to the 5 Bee Gate, line up against its side, then climb it, turn to face away from the hives and walk forward.
self.keyboard.multiTileWalk(["s", "a"], 55)
self.keyboard.tileWalk("s", 14.5)
self.keyboard.tileWalk("a", 8)
self.keyboard.tileWalk("w", 12)
self.keyboard.tileWalk("a", 5.5)
for _ in range(4):
    self.keyboard.press(".")
self.keyboard.tileWalk("w", 43)
