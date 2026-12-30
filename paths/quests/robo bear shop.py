# From the disk in front of Robo Bear: onto the ledge on his left, then up the ladder on its right side to the shop above him.
self.keyboard.tileWalk("s", 2)
self.keyboard.keyDown("a")
try:
    sleep(0.3)
    self.keyboard.press("space")
    sleep(0.6)
finally:
    self.keyboard.keyUp("a")
self.keyboard.tileWalk("w", 4)
self.keyboard.tileWalk("d", 12)
for _ in range(8):
    if is_stopped() or self.isBesideE(["shop"]):
        break
    self.keyboard.tileWalk("d", 0.75)
