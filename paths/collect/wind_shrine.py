self.goToField("pepper")
self.keyboard.multiTileWalk(["d", "w"], 30)
self.keyboard.tileWalk("s", 12)
# The edge of the shrine sticks out over its wall, and a jump made against the wall hits it from below.
# Step back first, so the player gets there near the top of the jump.
self.keyboard.tileWalk("a", 1.5)
self.keyboard.slowPress("space")
self.keyboard.tileWalk("d", 13.5)
self.keyboard.tileWalk("s", 4)
sleep(0.6)