from modules.controls.sleep import paused_seconds

result = False

window = self.robloxWindow
self.keyboard.walk("s", 7)
for _ in range(3):
    # Back into the corner by the rock, then a little left and stand still, a slide would carry into the jump
    self.keyboard.walk("d", 2)
    self.keyboard.walk("s", 2)
    self.keyboard.walk("a", 0.4)
    sleep(0.25)
    # Onto the ledge beside the green box. The short wait keeps it above the edge at every movespeed
    self.keyboard.press("space", 0.05)
    self.keyboard.hold(0.05)
    self.keyboard.walk("w", 0.53)
    sleep(0.5)
    # From against the box it is always the same jump over the rim and down the opening
    self.keyboard.walk("a", 0.5)
    sleep(0.25)
    self.keyboard.press("space", 0.05)
    self.keyboard.hold(0.2)
    self.keyboard.walk("a", 0.23)
    sleep(1)
    # Line up against the tunnel's left wall
    self.keyboard.walk("a", 1)
    sleep(0.5)
    if is_stopped():
        break
    # The bear can reach the way in, and the next jumps would then start from the hive
    if self.blueTextImageSearch("died"):
        self.died = True
        break
    # Inside, the left wall fills this strip with a flat green-grey, apart from a bee or token in front of it.
    # Snow and a white screen are brighter and neutral
    wall = mssScreenshotNP(
        int(window.mx + window.mw * 0.25), int(window.my + window.mh * 0.24),
        int(window.mw * 0.1), int(window.mh * 0.47),
    ).astype(int)
    blue, green, red = wall[:, :, 0], wall[:, :, 1], wall[:, :, 2]
    if ((80 < green) & (green < 200) & (green - red > 5) & (abs(blue - green) < 10)).mean() > 0.85:
        result = True
        break
if result:
    # Glide to the far end, walking is too slow to get past the bear
    self.keyboard.keyDown("d")
    while True:
        paused = paused_seconds()
        self.keyboard.press("space", 0.08)
        self.keyboard.hold(0.22)
        self.keyboard.press("space", 0.08)
        if paused_seconds() == paused:
            break
        # Paused between the jumps, land and open the parachute again
        self.keyboard.hold(1)
    self.keyboard.hold(5)
    self.keyboard.keyUp("d")
    self.keyboard.walk("s", 0.5)
