self.goToField("blue flower", "south")
self.keyboard.press("space")
self.keyboard.keyDown("a")
sleep(8)
self.keyboard.slowPress("space")
sleep(0.2)
self.keyboard.keyUp("a")
self.keyboard.walk("w",4)
self.keyboard.walk("d",5)
self.keyboard.walk("a",0.25)
self.keyboard.walk("s",1.3)
self.keyboard.walk("a",1)
#Jump up to Bucko Bee. The walking parts are set distances, so Haste doesn't carry the player past him
self.keyboard.keyDown("a", False)
try:
    self.keyboard.tileWait(1.5)
    self.keyboard.press("space", 0.05)
    self.keyboard.hold(0.18) #rise past the ledge first, Haste doesn't make a jump faster
    self.keyboard.tileWait(2.3)
finally:
    self.keyboard.keyUp("a", False)
