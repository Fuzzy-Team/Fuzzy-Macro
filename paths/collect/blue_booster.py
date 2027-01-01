# The booster is upstairs in the Blue HQ. The door is narrow, so line up on the walls before going in.
# Distances are in tiles.
if self.walksToField("blue flower"):
    # Starts at the foot of the hive ramp
    self.keyboard.multiTileWalk(["s", "a"], 88.875)
    self.keyboard.tileWalk("a", 27)
    sleep(0.05)
    for _ in range(2):
        self.keyboard.press(",")
    self.keyboard.tileWalk("w", 50)
else:
    # Glide from the cannon to the HQ end of Blue Flower
    self.keyboard.slowPress("e")
    sleep(0.1)
    try:
        self.keyboard.keyDown("a")
        sleep(0.7)
        self.keyboard.slowPress("space")
        self.keyboard.slowPress("space")
        sleep(4.45)
    finally:
        self.keyboard.keyUp("a")
    self.keyboard.slowPress("space")
    sleep(1)
    # Face the HQ
    for _ in range(2):
        self.keyboard.press(",")
    self.keyboard.multiTileWalk(["s", "a"], 4)
    self.keyboard.multiTileWalk(["w", "a"], 8)
    self.keyboard.tileWalk("w", 6)
    self.keyboard.tileWalk("s", 5)
    self.keyboard.tileWalk("d", 8)
    # Through the door
    self.keyboard.tileWalk("w", 30)

# Up to the booster
self.keyboard.slowPress("space")
self.keyboard.tileWalk("w", 6)
self.keyboard.tileWalk("d", 5)
self.keyboard.multiTileWalk(["d", "s"], 9)
self.keyboard.tileWalk("d", 4)
self.keyboard.tileWalk("a", 2)
self.keyboard.tileWalk("s", 21)
self.keyboard.multiTileWalk(["w", "a"], 3.4)
self.keyboard.tileWalk("a", 16)
