# Walk studs → Fuzzy walk(studs / 28); Sleep/Parachute ms → seconds

time.sleep(0.3)
self.keyboard.press("e", 0.05)
time.sleep(0.25)

self.keyboard.keyDown("w")
self.keyboard.keyDown("a")
self.keyboard.press("space", 0.05)
self.keyboard.press("space", 0.05)
time.sleep(2.5)
self.keyboard.keyUp("a")
time.sleep(2.15)
self.keyboard.keyUp("w")
time.sleep(1.2)  # SleepAlign — land without closing chute

self.keyboard.walk("d", 50 / 28)
self.keyboard.walk("w", 35 / 28)

self.keyboard.multiWalk(["s", "a"], 20 / 28)
self.keyboard.walk("w", 60 / 28)
self.keyboard.walk("a", 56 / 28)
self.keyboard.walk("w", 64 / 28)
self.keyboard.walk("a", 60 / 28)
self.keyboard.walk("s", 60 / 28)
self.keyboard.walk("w", 10 / 28)
