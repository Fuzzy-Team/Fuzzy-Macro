# clover to the ramp side of the hive row. Starts at the center of the field facing the hive (after faceDirection south), ends facing the same way.
# The short waits are where a skipped or reset task leaves the walk.
# The wall behind the field stops this walk. It is long enough to get there from anywhere in the field, because stopping
# short sends the walk right into the Instant Converter.
self.keyboard.tileWalk("w", 30)
time.sleep(0.1)
self.keyboard.tileWalk("d", 36)
time.sleep(0.1)
self.keyboard.tileWalk("s", 4.5)
time.sleep(0.1)
self.keyboard.tileWalk("d", 50.5)
time.sleep(0.1)
self.keyboard.tileWalk("w", 36)
time.sleep(0.1)
self.keyboard.tileWalk("s", 1.5)
time.sleep(0.1)
self.keyboard.tileWalk("d", 35)
time.sleep(0.1)
self.keyboard.tileWalk("s", 2.7)
