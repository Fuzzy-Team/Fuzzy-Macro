# Land in Bamboo the way the field path does, then walk right until the face of Panda Bear's raised yellow platform stops the character.
self.runPath("cannon_to_field/bamboo")
self.keyboard.tileWalk("d", 14)
# Walk along it past the leaderboard before hopping up. With Haste the hops carry the player behind the board, where its
# support blocks the way south.
self.keyboard.tileWalk("s", 6)
# Hop up onto the platform.
for _ in range(2):
    self.keyboard.keyDown("d")
    self.keyboard.slowPress("space")
    sleep(0.3)
    self.keyboard.keyUp("d")
# Go along the platform to his disk, stepping until the prompt shows. How far the hops carry varies, so check after every
# step and keep going south in between: a long walk right can pass his disk and drop off the far edge.
for key in ["s"] * 3 + ["d", "d", "s"] * 2 + ["d"] * 3 + ["s"] * 2:
    sleep(0.3)
    if self.isBesideE(["talk", "panda"]) or is_stopped():
        break
    self.keyboard.tileWalk(key, 1)
