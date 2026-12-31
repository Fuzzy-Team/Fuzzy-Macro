
self.keyboard.press(".")
self.keyboard.slowPress("e")
sleep(0.12)
self.keyboard.keyDown("w")
self.keyboard.slowPress("space")
self.keyboard.slowPress("space")
sleep(4.2)
self.keyboard.slowPress(",")
sleep(1.5)
self.keyboard.keyUp("w")
self.keyboard.slowPress("space")
sleep(0.5)
self.keyboard.walk("d",2.5)
self.keyboard.walk("w",0.6)
# Large avatars only fit through the gap by the brown block sideways: with Shift Lock on and
# the camera turned left, d still goes forward through it
self.enableShiftLock()
try:
    sleep(0.3)
    for _ in range(2):
        self.keyboard.press(",")
    sleep(0.2)
    self.keyboard.multiWalk(["d", "s"], 1)
    self.keyboard.keyDown("d", False)
    self.keyboard.keyDown("space", False)
    sleep(1.2)
finally:
    self.keyboard.keyUp("space", False)
    self.keyboard.keyUp("d", False)
    self.disableShiftLock()
for _ in range(2):
    self.keyboard.press(".")
self.moveMouseToDefault()
sleep(0.3)
self.keyboard.walk('w',2)
self.keyboard.keyDown("w")
self.keyboard.slowPress('space')
sleep(0.2)
self.keyboard.keyUp("w")
if self.beesmasOn():
    # A present blocks this ledge, without a hop the next jump is spent on it
    self.keyboard.walk('w',2)
    self.keyboard.keyDown("w")
    self.keyboard.slowPress('space')
    sleep(0.2)
    self.keyboard.keyUp("w")
self.keyboard.walk('w',4)
self.keyboard.slowPress(".")
self.keyboard.keyDown("w")
self.keyboard.slowPress('space')
sleep(0.2)
self.keyboard.keyUp("w")
self.keyboard.walk('w',7)
self.keyboard.slowPress(",")
self.keyboard.keyDown("d")
self.keyboard.slowPress('space')
sleep(0.2)
self.keyboard.keyUp("d")
self.keyboard.walk("d",1.9)
self.keyboard.walk("s",2.9)
for _ in range(2):
    self.keyboard.press(".")



    
