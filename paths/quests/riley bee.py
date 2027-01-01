self.keyboard.slowPress(".")
self.keyboard.slowPress("e")
time.sleep(0.12)
self.keyboard.keyDown("w")
self.keyboard.slowPress("space")
self.keyboard.slowPress("space")
time.sleep(2.2)
self.keyboard.slowPress(".")
time.sleep(0.5)
self.keyboard.keyUp("w")
time.sleep(0.6)
self.keyboard.slowPress("space")
time.sleep(0.5)
self.keyboard.walk("w",1.8)
#Jump up to Riley Bee. The walking parts are set distances, so Haste doesn't carry the player past him
self.keyboard.keyDown("w", False)
try:
    self.keyboard.tileWait(1.5)
    self.keyboard.press("space", 0.05)
    self.keyboard.hold(0.18) #rise past the ledge first, Haste doesn't make a jump faster
    self.keyboard.tileWait(2.3)
finally:
    self.keyboard.keyUp("w", False)




    
