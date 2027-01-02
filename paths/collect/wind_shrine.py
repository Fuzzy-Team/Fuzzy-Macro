self.goToField("pepper")
self.keyboard.multiTileWalk(["d", "w"], 30)
self.keyboard.tileWalk("s", 12)
# The edge of the shrine sticks out a little over its wall, and a jump made against the wall can hit it from below.
# A small step back clears it; from further away the jump falls short. A second jump makes up for a missed first one,
# and when the first one worked it only hops on the shrine.
for tiles in (2, 10.5):
    self.keyboard.tileWalk("a", 0.25)
    self.keyboard.slowPress("space")
    self.keyboard.tileWalk("d", tiles)
    sleep(0.6)
self.keyboard.tileWalk("s", 4)
sleep(0.6)