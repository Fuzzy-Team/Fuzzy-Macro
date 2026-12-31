from modules.controls.sleep import paused_seconds

window = self.robloxWindow
result = False
self.keyboard.walk("s", 7)
# Movespeed and lag shift the landing, so each try jumps a different distance
for hop in (0.6, 0.55, 0.5, 0.65, 0.7):
    # Land on the step, then jump over the wall into the tunnel
    self.keyboard.walk("d", 2)
    self.keyboard.walk("s", 2)
    self.keyboard.walk("a", 0.25)
    self.keyboard.press("space")
    self.keyboard.walk("w", hop)
    sleep(0.5)
    self.keyboard.press("space")
    # Hold left through the whole jump and up to the tunnel's left wall
    self.keyboard.walk("a", 2.5)
    sleep(0.5)
    if is_stopped():
        break
    # The bear can reach the way in, and the next jumps would then start from the hive
    if self.blueTextImageSearch("died"):
        self.died = True
        break
    # Inside, the left wall fills this strip with one flat green-grey, snow and a white screen are brighter and neutral
    wall = mssScreenshotNP(
        int(window.mx + window.mw * 0.25), int(window.my + window.mh * 0.24),
        int(window.mw * 0.1), int(window.mh * 0.47),
    )[:, :, :3]
    blue, green, red = wall.mean(axis=(0, 1))
    if 80 < green < 200 and green - red > 5 and abs(blue - green) < 10 and wall.std(axis=(0, 1)).max() < 12:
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
