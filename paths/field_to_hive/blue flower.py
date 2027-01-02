# blue flower to the ramp side of the hive row, all on the ground. Starts facing the hive (after faceDirection south), ends facing the same way.
# The walks that end at a wall are long enough to get there from anywhere in the field, and from the edge Bamboo's walk home drops to.
# The short waits are where a skipped or reset task leaves the walk.
self.keyboard.tileWalk("w", 24)  # the wall under Clover
time.sleep(0.1)
self.keyboard.tileWalk("s", 6)
time.sleep(0.1)
self.keyboard.tileWalk("d", 64)  # the ramp beside Mushroom
time.sleep(0.1)
self.keyboard.tileWalk("w", 46)  # the fence behind Dandelion
time.sleep(0.1)
self.keyboard.tileWalk("s", 4.5)
time.sleep(0.1)
self.keyboard.tileWalk("d", 34)
time.sleep(0.1)
self.keyboard.tileWalk("w", 36)
time.sleep(0.1)
self.keyboard.tileWalk("s", 1.5)
time.sleep(0.1)
self.keyboard.tileWalk("d", 35)
time.sleep(0.1)
self.keyboard.tileWalk("s", 2.7)
