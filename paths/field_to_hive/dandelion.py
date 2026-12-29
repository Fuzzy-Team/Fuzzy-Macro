# dandelion to the ramp side of the hive row. Starts at the center of the field facing the hive (after faceDirection south), ends facing the same way.
# A gather can end anywhere on the field, so line up on the right part of the fence first, then back off to the way between the white stand and the bee shop.
# The short waits are where a skipped or reset task leaves the walk.
self.keyboard.tileWalk("d", 9)
time.sleep(0.1)
self.keyboard.tileWalk("w", 25)
time.sleep(0.1)
self.keyboard.tileWalk("s", 9)
time.sleep(0.1)
# behind the stand until the Sunflower fence stops the walk, so the next steps start from the same place
self.keyboard.tileWalk("d", 30)
time.sleep(0.1)
# past the shop to the hives, left of the brown board
self.keyboard.tileWalk("a", 1.5)
self.keyboard.tileWalk("w", 45)
time.sleep(0.1)
self.keyboard.walk("s",0.35)
self.keyboard.walk("d",3, False)
# no push into hive 1 to line up here: the player can climb it, then misses every hive
self.keyboard.walk("s",0.29)
self.keyboard.walk("a",0.39)
