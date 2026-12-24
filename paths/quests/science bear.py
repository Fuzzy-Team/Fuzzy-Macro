self.keyboard.press("e", 0.1)
sleep(0.5)
for _ in range(4):
    self.keyboard.slowPress(".")
# Glide right off the cannon toward the yellow cannon.
self.keyboard.keyDown("d")
try:
    sleep(1)
    self.keyboard.slowPress("space")
    sleep(0.5)
    self.keyboard.slowPress("space")
    sleep(2.9)
finally:
    self.keyboard.keyUp("d")
# Close the parachute and land on the 10 bee ledge before walking.
self.keyboard.slowPress("space")
sleep(1.0)
# Walk North and West into the pocket West of the ramp.
self.keyboard.tileWalk("s", 10)
self.keyboard.tileWalk("d", 22.5)
for _ in range(4):
    self.keyboard.slowPress(",")
self.keyboard.tileWalk("a", 10)
# Over-long walks pin every walk speed into the same concave corner: the North retaining wall meets the ramp's West skirt.
self.keyboard.tileWalk("w", 30)
self.keyboard.tileWalk("d", 30)
# Step South past the skirt tip and East into the ramp mouth, then climb to the back wall and slide right to Science Bear.
self.keyboard.tileWalk("s", 12)
self.keyboard.tileWalk("d", 4.5)
self.keyboard.tileWalk("w", 32)
self.keyboard.multiTileWalk(["w", "d"], 20)
# The slide stops against the step at the back right of the white disk in front of Science Bear: slide left along the back wall until his prompt shows.
# Stepping back here can drop the player into Tunnel Bear.
for _ in range(12):
    if is_stopped():
        break
    sleep(0.6)
    if self.isBesideE(["talk", "science"]):
        break
    self.keyboard.multiTileWalk(["w", "a"], 0.5)
