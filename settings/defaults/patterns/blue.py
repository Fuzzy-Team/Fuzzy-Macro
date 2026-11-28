if sizeword.lower() == "xs":
    size = 0.25
elif sizeword.lower() == "s":
    size = 0.5
elif sizeword.lower() == "l":
    size = 1
elif sizeword.lower() == "xl":
    size = 1.25
else:
    size = 0.75

size = size/5.5

rightkey = tcfbkey
leftkey = afcfbkey
backkey = tclrkey
fwdkey = afclrkey
nm_walk = self.keyboard.walk

for i in range(width):
	nm_walk(fwdkey,7*size)
	nm_walk(rightkey,13*size)
	nm_walk(leftkey,8.5*size)
	nm_walk(backkey,13*size)
	nm_walk(leftkey,2*size)
	nm_walk(fwdkey,9*size)
	nm_walk(leftkey,2*size)
	nm_walk(backkey,9*size)
	nm_walk(leftkey,2*size)
	nm_walk(fwdkey,9*size)
	nm_walk(leftkey,2*size)
	nm_walk(backkey,9*size)
	nm_walk(leftkey,2*size)
	nm_walk(fwdkey,9*size)
	nm_walk(rightkey,1*size)
	nm_walk(backkey,9*size)
	nm_walk(rightkey,2*size)
	nm_walk(fwdkey,9*size)
	nm_walk(rightkey,2*size)
	nm_walk(backkey,9*size)
	nm_walk(rightkey,2*size)
	nm_walk(fwdkey,9*size)
	nm_walk(rightkey,3*size)
	nm_walk(backkey,9*size)
	nm_walk(leftkey,2*size)
	nm_walk(fwdkey,9*size)
	nm_walk(leftkey,2*size)
	nm_walk(backkey,9*size)
	nm_walk(leftkey,2*size)
	nm_walk(fwdkey,9*size)
	nm_walk(leftkey,2*size)
	nm_walk(backkey,9*size)
	nm_walk(leftkey,2*size)
	nm_walk(fwdkey,9*size)
	nm_walk(rightkey,1*size)
	nm_walk(backkey,9*size)
	nm_walk(rightkey,2*size)
	nm_walk(fwdkey,9*size)
	nm_walk(rightkey,2*size)
	nm_walk(backkey,9*size)
	nm_walk(rightkey,2*size)
	nm_walk(fwdkey,9*size)
time.sleep(0.02)