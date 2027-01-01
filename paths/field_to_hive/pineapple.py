self.keyboard.walk("s",3)
self.keyboard.walk("w",0.15)
self.keyboard.walk("a",6)
self.keyboard.walk("w",10)
self.keyboard.walk("d",4)
self.keyboard.walk("s",0.5)
self.keyboard.walk("a",0.1)
from modules.controls.sleep import paused_seconds

self.keyboard.keyDown("s", False)
try:
    self.keyboard.tileWait(1.5)
    self.keyboard.press("space", 0.05)
    self.keyboard.hold(0.18) #rise past the ledge first, Haste doesn't make a jump faster
    #With Haste the player often stopped short of the prompt, so go a little further. The time limit is how long this takes
    #without Haste, so a Haste that is read too low doesn't carry the player past it
    self.keyboard.tileWait(
        2.1,
        until=lambda end=time.monotonic() - paused_seconds() + 0.19*28/ws, paused=paused_seconds: time.monotonic() - paused() >= end,
    )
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

    
