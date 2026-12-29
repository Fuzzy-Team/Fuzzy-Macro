window = self.robloxWindow
result = False
self.keyboard.walk("s", 7)
for _ in range(5):
    # Land on the step, then jump over the wall into the tunnel
    self.keyboard.walk("d", 2)
    self.keyboard.walk("s", 2)
    self.keyboard.walk("a", 0.25)
    self.keyboard.press(" ")
    self.keyboard.walk("w", 0.6)
    sleep(0.5)
    self.keyboard.press(" ")
    self.keyboard.walk("a", 0.5)
    sleep(1)
    # Line up against the left wall
    self.keyboard.walk("a", 2)
    sleep(0.5)
    if is_stopped():
        break
    # The bear can reach the way in, and the next jumps would then start from the hive
    if self.blueTextImageSearch("died"):
        self.died = True
        break
    # A light, even wall on the right means inside, outside it is dark rock
    wall = mssScreenshotNP(
        int(window.mx + window.mw * 0.755), int(window.my + window.mh * 0.24),
        int(window.mw * 0.1), int(window.mh * 0.11),
    )[:, :, :3]
    if wall.mean() > 130 and wall.std() < 20:
        result = True
        break
if result:
    # Glide to the far end, walking is too slow to get past the bear
    self.keyboard.keyDown("d")
    self.keyboard.slowPress("space")
    self.keyboard.slowPress("space")
    self.keyboard.hold(5)
    self.keyboard.keyUp("d")
    self.keyboard.walk("s", 0.5)
