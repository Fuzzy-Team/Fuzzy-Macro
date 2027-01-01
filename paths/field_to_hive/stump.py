self.keyboard.walk("s",5)
self.keyboard.walk("d",6)
self.keyboard.walk("w",9)
self.keyboard.walk("d",2)
self.keyboard.keyDown("d", False)
try:
    self.keyboard.tileWait(1.5)
    self.keyboard.press("space", 0.05)
    self.keyboard.hold(0.18) #rise past the ledge first, Haste doesn't make a jump faster
    self.keyboard.tileWait(1.4)
finally:
    self.keyboard.keyUp("d", False)
self.keyboard.walk("w",7)
self.keyboard.walk("d",4)
self.keyboard.walk("s",0.5)
self.keyboard.walk("a",0.1)
self.keyboard.keyDown("s", False)
try:
    self.keyboard.tileWait(1.5)
    self.keyboard.press("space", 0.05)
    self.keyboard.hold(0.18) #rise past the ledge first, Haste doesn't make a jump faster
    self.keyboard.tileWait(1.4)
finally:
    self.keyboard.keyUp("s", False)
self.keyboard.walk("s",0.05)
time.sleep(2)
self.keyboard.slowPress("e")
self.keyboard.walk("w",4)
self.keyboard.walk("s",0.2)
self.keyboard.walk("d",4)
self.keyboard.walk("w",1)
self.keyboard.walk("s",0.6)


    
