"""Where a gather stands and places sprinklers in a field. Shared by the gather and the Gather tab preview."""

#how many sprinklers each sprinkler type places
sprinklerCount = {
    "basic":1,
    "silver":2,
    "golden":3,
    "gold":3,
    "diamond":4,
    "saturator":1,
    "supreme":1,
}

#studs a field dimension covers per millisecond (the dimensions are walk times at 18 studs/s), and studs per tile
STUDS_PER_MS = 18/1000
STUDS_PER_TILE = 4
#the sprinkler offset setting is in flowers
STUDS_PER_FLOWER = 3.908

#sprinklers can't be placed within 8 tiles of each other unless placed middair. One more tile covers walking error
MIN_SPRINKLER_GAP = 9

#where to place each sprinkler so every one covers its own part of the field
#the field is split into equal zones, one per sprinkler: 2 and 3 sprinklers are strips along the longer side, 4 is a square
#fieldDimensions is the [length, width] from startLocationDimensions
#spots and start are (right, up) tile offsets from the field center. The spots are ordered to walk the shortest way from start
#with spacing (studs between neighbouring sprinklers) the same layout is centered on start, inside the field, instead of spread across it
def sprinklerSpots(count, fieldDimensions, start=(0, 0), spacing=0):
    halfUp, halfRight = [ms*STUDS_PER_MS/STUDS_PER_TILE for ms in fieldDimensions]
    rows, cols = {2:(2, 1), 3:(3, 1), 4:(2, 2)}.get(count, (1, 1))
    if halfRight > halfUp:
        rows, cols = cols, rows
    if spacing > 0:
        step = spacing/STUDS_PER_TILE
        #kept inside the field, so a large spacing or a start near an edge never places outside it
        ups = [max(-halfUp, min(halfUp, start[1] + (i - (rows-1)/2)*step)) for i in range(rows)]
        rights = [max(-halfRight, min(halfRight, start[0] + (i - (cols-1)/2)*step)) for i in range(cols)]
    else:
        #the center of each zone, from -half to +half
        ups = [((2*i+1)/rows - 1)*halfUp for i in range(rows)]
        rights = [((2*i+1)/cols - 1)*halfRight for i in range(cols)]
    remaining = [(right, up) for up in ups for right in rights]
    ordered = []
    here = start
    while remaining:
        nearest = min(remaining, key=lambda spot: abs(spot[0] - here[0]) + abs(spot[1] - here[1]))
        remaining.remove(nearest)
        ordered.append(nearest)
        here = nearest
    return ordered


#ms (up, right) from the field center that the gather walks to reach its start location
def startLocationMs(fieldDimensions, startLocation, distance):
    flen, fwid = [x*distance/10 for x in fieldDimensions]
    up = right = 0
    if "upper" in startLocation or "top" in startLocation:
        up = flen
    elif "lower" in startLocation or "bottom" in startLocation:
        up = -flen
    if "left" in startLocation:
        right = -fwid
    elif "right" in startLocation:
        right = fwid
    return up, right


#the field's sprinkler offset setting, in (right, up) tiles
def sprinklerOffsetTiles(fieldSetting):
    return tuple(float(fieldSetting.get(key, 0) or 0)*STUDS_PER_FLOWER/STUDS_PER_TILE for key in ("sprinkler_offset_x", "sprinkler_offset_y"))
