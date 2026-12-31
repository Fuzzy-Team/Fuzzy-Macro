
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
# Press into the corner by the brown block, then jump right past it. Large avatars get stuck jumping forward here
self.keyboard.multiWalk(["w", "d"], 1)
try:
    self.keyboard.keyDown("d", False)
    self.keyboard.keyDown("space", False)
    sleep(1.2)
finally:
    self.keyboard.keyUp("space", False)
    self.keyboard.keyUp("d", False)
sleep(0.5)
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



    
