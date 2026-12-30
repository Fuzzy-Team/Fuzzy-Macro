from modules.screen.screenshot import mssScreenshotNP


def getPixelColor(x, y):
    im = mssScreenshotNP(x, y, 1, 1)
    return tuple(int(c) for c in im[0, 0])[:-1][::-1]


def rgb_to_dec(r, g, b):
      return (r * 256 * 256) + (g * 256) + b
    
# Fallback stops for the Bee Swarm pollen bar gradient when display color
# management (e.g. macOS Display P3, True Tone, or Night Shift) shifts a pixel
# outside Natro's exact sRGB hex buckets.
_POLLEN_GRADIENT_STOPS = (
    # sRGB bucket midpoints (5% .. 100%)
    (5,   0x42, 0xFE, 0x82),
    (10,  0x43, 0xFC, 0x84),
    (15,  0x46, 0xF8, 0x83),
    (20,  0x49, 0xF4, 0x81),
    (25,  0x4D, 0xEE, 0x7E),
    (30,  0x52, 0xE7, 0x7B),
    (35,  0x58, 0xDF, 0x78),
    (40,  0x5E, 0xD6, 0x74),
    (45,  0x65, 0xCC, 0x70),
    (50,  0x6E, 0xC1, 0x6A),
    (55,  0x76, 0xB4, 0x65),
    (60,  0x80, 0xA6, 0x5F),
    (65,  0x8A, 0x97, 0x58),
    (70,  0x96, 0x87, 0x51),
    (75,  0xA2, 0x76, 0x4A),
    (80,  0xAF, 0x64, 0x42),
    (85,  0xBD, 0x52, 0x3B),
    (90,  0xCC, 0x3E, 0x32),
    (95,  0xDC, 0x2B, 0x2A),
    (100, 0xF7, 0x00, 0x17),
    # Same stops converted from sRGB to Display P3 (D65)
    (5,   129, 250, 143),
    (10,  129, 249, 145),
    (15,  128, 245, 143),
    (20,  128, 241, 141),
    (25,  127, 235, 138),
    (30,  127, 228, 134),
    (35,  127, 220, 131),
    (40,  127, 211, 126),
    (45,  128, 202, 122),
    (50,  130, 191, 115),
    (55,  132, 178, 110),
    (60,  136, 165, 103),
    (65,  140, 151, 95),
    (70,  147, 136, 88),
    (75,  155, 120, 81),
    (80,  165, 104, 73),
    (85,  176, 88,  66),
    (90,  188, 73,  58),
    (95,  202, 61,  53),
    (100, 227, 49,  43),
)


def _nearest_pollen_percent(r, g, b):
    # Neutral gray/white/black/warm-gray pixels belong to an empty bar, HUD text, or wood/stone,
    # never the colored pollen fill (every stop in sRGB and Display P3 has chroma >= 56).
    if max(r, g, b) - min(r, g, b) < 45:
        return 0
    best_pct = 0
    best_dist2 = 22 * 22 + 1
    for pct, sr, sg, sb in _POLLEN_GRADIENT_STOPS:
        dist2 = (r - sr) * (r - sr) + (g - sg) * (g - sg) + (b - sb) * (b - sb)
        if dist2 < best_dist2:
            best_dist2 = dist2
            best_pct = pct
    return best_pct


def bpc(x,y):
    pix = getPixelColor(x,y)
    col = rgb_to_dec(*pix)
    perc = 0
    #natro's backpack calc
    if col & 0xFF0000 <= 0x690000: # less or equal to 50%
        if(col & 0xFF0000 <= 0x4B0000) : #less or equal to 25%
            if(col & 0xFF0000 <= 0x420000) : #less or equal to 10%
                if((col & 0xFF0000 > 0x410000) and (col & 0x00FFFF <= 0x00FF80) and (col & 0x00FFFF > 0x00FC85)): #greater than 5%
                    perc=5
                            
            else: #greater than 10%
                if((col & 0xFF0000 <= 0x470000)) : #less or equal to 20%
                    if((col & 0xFF0000 <= 0x440000) and (col & 0x00FFFF <= 0x00FE85) and (col & 0x00FFFF > 0x00F984)): #less or equal to 15%
                        perc=10
                    elif((col & 0xFF0000 > 0x440000) and (col & 0x00FFFF <= 0x00FB84) and (col & 0x00FFFF > 0x00F582)): #greater than 15%
                        perc=15
                                    
                elif((col & 0xFF0000 > 0x470000) and (col & 0x00FFFF <= 0x00F782) and (col & 0x00FFFF > 0x00F080)): #greater than 20%
                    perc=20
                            
                    
        else: #greater than 25%
            if(col & 0xFF0000 <= 0x5B0000) : #less or equal to 40%
                if((col & 0xFF0000 <= 0x4F0000) and (col & 0x00FFFF <= 0x00F280) and (col & 0x00FFFF > 0x00EA7D)): #less or equal to 30%
                    perc=25
                else : #greater than 30%
                    if((col & 0xFF0000 <= 0x550000) and (col & 0x00FFFF <= 0x00EC7D) and (col & 0x00FFFF > 0x00E37A)): #less or equal to 35%
                        perc=30
                    elif((col & 0xFF0000 > 0x550000) and (col & 0x00FFFF <= 0x00E57A) and (col & 0x00FFFF > 0x00DA76)): #greater than 35%
                        perc=35
                        
                
            else: #greater than 40%
                if((col & 0xFF0000 <= 0x620000) and (col & 0x00FFFF <= 0x00DC76) and (col & 0x00FFFF > 0x00D072)): #less or equal to 45%
                    perc=40
                elif((col & 0xFF0000 > 0x620000) and (col & 0x00FFFF <= 0x00D272) and (col & 0x00FFFF > 0x00C66D)): #greater than 45%
                    perc=45
                            
                    
            
    else : #greater than 50%
        if(col & 0xFF0000 <= 0x9C0000) : #less or equal to 75%
            if(col & 0xFF0000 <= 0x850000) : #less or equal to 65%
                if(col & 0xFF0000 <= 0x7B0000) : #less or equal to 60%
                    if((col & 0xFF0000 <= 0x720000) and (col & 0x00FFFF <= 0x00C86D) and (col & 0x00FFFF > 0x00BA68)): #less or equal to 55%
                        perc=50
                    elif ((col & 0xFF0000 > 0x720000) and (col & 0x00FFFF <= 0x00BC68) and (col & 0x00FFFF > 0x00AD62)): #greater than 55%
                        perc=55
                                    
                elif((col & 0xFF0000 > 0x7B0000) and (col & 0x00FFFF <= 0x00AF62) and (col & 0x00FFFF > 0x009E5C)): #greater than 60%
                    perc=60
            else : #greater than 65%
                if((col & 0xFF0000 <= 0x900000) and (col & 0x00FFFF <= 0x00A05C) and (col & 0x00FFFF > 0x008F55)): #less or equal to 70%
                    perc=65
                elif((col & 0xFF0000 > 0x900000) and (col & 0x00FFFF <= 0x009155) and (col & 0x00FFFF > 0x007E4E)): #greater than 70%
                    perc=70
                            
                    
        else: #greater than 75%
            if((col & 0xFF0000 <= 0xC40000)): #less or equal to 90%
                if((col & 0xFF0000 <= 0xA90000) and (col & 0x00FFFF <= 0x00804E) and (col & 0x00FFFF > 0x006C46)) : #less or equal to 80%
                    perc=75
                else: #greater than 80%
                    if((col & 0xFF0000 <= 0xB60000) and (col & 0x00FFFF <= 0x006E46) and (col & 0x00FFFF > 0x005A3F)) : #less or equal to 85%
                        perc=80
                    elif((col & 0xFF0000 > 0xB60000) and (col & 0x00FFFF <= 0x005D3F) and (col & 0x00FFFF > 0x004637)): #greater than 85%
                        perc=85
                                    
                            
            else: #greater than 90%
                if((col & 0xFF0000 <= 0xD30000) and (col & 0x00FFFF <= 0x004A37) and (col & 0x00FFFF > 0x00322E)) : #less or equal to 95%
                    perc=90
                else: #greater than 95%
                    if col == 0xF70017 or (pix[0] >= 0xE0 and pix[1] <= 0x34 and pix[2] <= 0x34): #is equal to 100%
                        perc=100
                    elif((col & 0x00FFFF <= 0x00342E)):
                        perc=95
    if perc == 0:
        perc = _nearest_pollen_percent(*pix)
    return perc
