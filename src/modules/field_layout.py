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


#each field's flowers and walls in studs, with north up (the hives are south)
#(width, height, {side: studs from the field's edge to the wall, negative inside the field}, (white, red, blue) share of the flowers)
FIELD_MAPS = {
    "sunflower": (80, 132, {"top": 41, "left": 3.5}, (0.7, 0.15, 0.15)),
    "dandelion": (144, 72, {"bottom": 0.5, "right": 21}, (0.85, 0.05, 0.1)),
    "mushroom": (128, 92, {"top": 0, "left": 4, "right": 3}, (0.3, 0.7, 0)),
    "blue flower": (172, 68, {"top": 0, "bottom": 0, "right": 24}, (0.3, 0, 0.7)),
    "clover": (104, 116, {"bottom": 4, "right": 47.5}, (0.34, 0.33, 0.33)),
    "strawberry": (88, 104, {"top": 0, "left": 0}, (0.25, 0.75, 0)),
    "spider": (112, 104, {"top": -4}, (1, 0, 0)),
    "bamboo": (156, 72, {"top": 0, "right": 4}, (0.25, 0, 0.75)),
    "pineapple": (132, 92, {"top": 0, "left": 0}, (0.9, 0.05, 0.05)),
    "stump": (100, 108, {}, (0.18, 0.07, 0.75)),
    "cactus": (132, 72, {"right": 3}, (0.06, 0.47, 0.47)),
    "pumpkin": (132, 68, {"top": 0, "right": 3}, (0.6, 0.2, 0.2)),
    "pine tree": (92, 124, {"top": 3, "left": 0}, (0.15, 0, 0.85)),
    "rose": (124, 80, {"top": 3, "right": 0}, (0.15, 0.85, 0)),
    "mountain top": (96, 112, {"top": 21}, (0, 0.5, 0.5)),
    "pepper": (84, 108, {"top": 19, "bottom": 22.3, "left": 12}, (0.15, 0.85, 0)),
    "coconut": (120, 84, {"bottom": 5, "left": 0, "right": 0}, (0.9, 0.1, 0)),
}

#rocks and other solid things the player can't walk through, as (west, south, east, north) studs from the field center
FIELD_SOLIDS = {
    #the rock that closes the south-west corner, which corner patterns push against
    "sunflower": [(-49, -90, -24, -66)],
}

#counterclockwise, so turning the map a quarter left moves each side on by one
MAP_SIDES = ("top", "left", "bottom", "right")


#the field as the camera faces when the player lands. faceNorthKeys are the camera turns from there to north
def landingFieldMap(field, faceNorthKeys):
    if field not in FIELD_MAPS:
        return None
    width, height, walls, flowers = FIELD_MAPS[field]
    quarterTurns = sum(1 if key == "," else -1 for key in faceNorthKeys or [])//2
    turned = {side: MAP_SIDES[(i + quarterTurns) % 4] for i, side in enumerate(MAP_SIDES)}
    if quarterTurns % 2:
        width, height = height, width
    solids = []
    for left, bottom, right, top in FIELD_SOLIDS.get(field, []):
        for _ in range(quarterTurns % 4):
            left, bottom, right, top = -top, left, -bottom, right
        solids.append([left, bottom, right, top])
    return {"width": width, "height": height, "walls": {turned[side]: studs for side, studs in walls.items()}, "solids": solids,
            "flowers": list(flowers), "hives": turned["bottom"]}
