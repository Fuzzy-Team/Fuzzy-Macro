# Robo Bear faces East from the far West end of the Rose Field, between the Red HQ (South) and the Badge Bearer's Guild.
self.goToField("rose", "south")
for _ in range(2):
    self.keyboard.press(".")
self.keyboard.tileWalk("w", 24)
# Climb the steps to his platform, then slide South along it until his prompt shows.
for step in range(14):
    if is_stopped() or self.isBesideE(["talk", "robo"]):
        break
    self.keyboard.tileWalk("a", 1.5)
    self.keyboard.keyDown("w")
    try:
        self.keyboard.press("space")
        sleep(0.5)
    finally:
        self.keyboard.keyUp("w")
