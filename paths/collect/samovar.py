def jump(self):
    self.keyboard.keyDown("w", False)
    self.keyboard.tileWait(0.8)
    self.keyboard.press("space", 0.05)
    self.keyboard.tileWait(3.2)
    self.keyboard.keyUp("w", False)
    sleep(0.5) #land first, a second Space in the air opens the glider

self.runPath("cannon_to_field/stump")
self.keyboard.press(',')
self.keyboard.press(',')
self.keyboard.walk("w",5)
jump(self)
self.keyboard.walk("w",5)
self.keyboard.press(',')
jump(self)
self.keyboard.press('.')
self.keyboard.press('.')
jump(self)

    
