#Ahk code converted by Fuzzy Macro


for i in range(1, width + 1):
	self.keyboard.keyDown(tcfbkey, False)
	self.keyboard.keyDown(tclrkey, False)
	self.keyboard.tileWait(5 * size + i)
	self.keyboard.keyUp(tclrkey, False)
	self.keyboard.keyDown(afclrkey, False)
	self.keyboard.tileWait(5 * size + i)
	self.keyboard.keyUp(tcfbkey, False)
	self.keyboard.keyDown(afcfbkey, False)
	self.keyboard.tileWait(5 * size + i)
	self.keyboard.keyUp(afclrkey, False)
	self.keyboard.keyDown(tclrkey, False)
	self.keyboard.tileWait(5 * size + i)
	self.keyboard.keyUp(tclrkey, False)
	self.keyboard.keyUp(afcfbkey, False)
