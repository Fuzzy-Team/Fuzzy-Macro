//name of a field with its stamp picture in front, for dropdowns
//field: "pine_tree" or "pine tree"
function fieldLabel(field){
    return `<img src="./assets/items/tasks/${field.toLowerCase().replaceAll(" ","_")}_field.png" class="icon-img">${toTitleCase(field.replaceAll("_"," "))}`
}

//ways to get back to the hive, for dropdowns
const returnOptions = [
    { label: '<img src="./assets/stickers/red-wailing-cry.png" class="icon-img">Reset (loses pollen)', value: "reset" },
    '<img src="./assets/stickers/yellow-walking-wiggly-person.png" class="icon-img">Walk',
    '<img src="./assets/icons/config/rejoin.svg" class="icon-img">Rejoin',
    '<img src="./assets/icons/whirligig.png" class="icon-img">Whirligig',
]

//the same ways as cards, for settings with room to say what each one does
const returnCards = [
    {
        value: "reset", name: "Reset", hint: "Respawns at the hive, but loses your pollen",
        icon: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 12a8 8 0 1 0 2.6-5.9"/><path d="M4 3.5V8h4.5"/></svg>',
    },
    {
        value: "walk", name: "Walk", hint: "Keeps your pollen and uses no items",
        icon: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="13" cy="4.5" r="1.8"/><path d="M12.5 8.5l-2 5.5 3.5 2.5 1 5M10.5 14L9 17.5l-3 3M12.5 8.5L9 10.5 8 13.5M12.5 8.5l2.5 3 3 1"/></svg>',
    },
    {
        value: "whirligig", name: "Whirligig", hint: "Keeps your pollen and uses one Whirligig",
        icon: '<img src="./assets/icons/whirligig.png" alt="">',
    },
    {
        value: "rejoin", name: "Rejoin", hint: "Leaves the game and joins again",
        icon: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 4h5v16h-5M4 12h10M10.5 8l4 4-4 4"/></svg>',
    },
]
const returnOverrideCards = [
    {
        value: "no override", name: "No Override", hint: "Uses the field's own setting",
        icon: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 9h14M5 15h14"/></svg>',
    },
    ...returnCards,
]

//utility function to convert them to an array of images and names
//if v is null, no img is made
//if right is true, image appears on the right of text
function toImgArray(emojiObj, right = false){
    out = []
    for (const [k,v] of Object.entries(emojiObj)) {
        const imgHTML = v? `<img src="./assets/icons/${v}.png" class="icon-img${right ? " icon-after" : ""}">`: ''
        const text = toTitleCase(k.replaceAll("_"," "))
        out.push( right? `${text}${imgHTML}`: `${imgHTML}${text}`)
    }
    return out
}

const gatherFields = [
    "sunflower",
    "dandelion",
    "mushroom",
    "blue_flower",
    "clover",
    "strawberry",
    "spider",
    "bamboo",
    "pineapple",
    "stump",
    "cactus",
    "pumpkin",
    "pine_tree",
    "rose",
    "mountain_top",
    "pepper",
    "coconut",
    "hive_hub",
]

const collectEmojis = {
    wealth_clock: "🕒",
    honey_dispenser: "🍯",
    blueberry_dispenser: "🔵",
    strawberry_dispenser: "🍓",
    coconut_dispenser: "🥥",
    royal_jelly_dispenser: "💎",
    treat_dispenser: "🦴",
    ant_pass_dispenser: "🎫",
    buy_ant_pass: "🎟️",
    robo_pass_dispenser: "🤖",
    glue_dispenser: "🧴",
    stockings: "🧦",
    feast: "🍽️",
    gingerbread: "🍪",
    samovar: "🏺",
    snow_machine: "❄️",
    lid_art: "🖼️",
    candles: "🕯️",
    wreath: "🎄",
    gummy_beacon: "💜",
    sticker_printer: "🖨️",
    mondo_buff: "🐣",
    memory_match: "🍍",
    mega_memory_match: "🌟",
    extreme_memory_match: "🌶️",
    winter_memory_match: "❄️",
    wind_shrine: "🌬️",
    honeystorm: "🟧",
    Auto_Field_Boost: "🎲"
    

}

const killEmojis = {
    stinger_hunt: "😈",
    scorpion: "",
    werewolf: "",
    ladybug: "",
    rhinobeetle: "",
    spider: "",
    mantis: "",
    ant_challenge: "🎯",
    robo_bear_challenge: "🤖",
    coconut_crab: "",
    king_beetle: "",
    tunnel_bear: "",
    stump_snail: "🐌",
}

const nectarIcons = {
    comforting: "comforting",
    motivating: "motivating",
    satisfying: "satisfying",
    refreshing: "refreshing",
    invigorating: "invigorating"
}
const fieldNectarIcons = {
    none: null,
    sunflower: "satisfying",
    dandelion: "comforting",
    mushroom: "motivating",
    blue_flower: "refreshing",
    clover: "invigorating",
    strawberry: "refreshing",
    spider: "motivating",
    bamboo: "comforting",
    pineapple: "satisfying",
    stump: "motivating",
    cactus: "invigorating",
    pumpkin: "satisfying",
    pine_tree: "comforting",
    rose: "motivating",
    mountain_top: "invigorating",
    pepper: "invigorating",
    coconut: "refreshing"
}

const planterIcons = {
    none: null,
    paper: "paper_planter",
    ticket: "ticket_planter",
    festive: "festive_planter",
    sticker: "sticker_planter",
    plastic: "plastic_planter",
    candy: "candy_planter",
    red_clay: "red_clay_planter",
    blue_clay: "blue_clay_planter",
    tacky: "tacky_planter",
    pesticide: "pesticide_planter",
    'heat-treated': "heat-treated_planter",
    hydroponic: "hydroponic_planter",
    petal: "petal_planter",
    planter_of_plenty: "planter_of_plenty_planter"
}

const blenderIcons = {
    none: null,
    red_extract: "red_extract",
    blue_extract: "blue_extract",
    enzymes: "enzymes",
    oil: "oil",
    glue: "glue",
    tropical_drink: "tropical_drink",
    gumdrops: "gumdrops",
    moon_charm: "moon_charm",
    glitter: "glitter",
    star_jelly: "star_jelly",
    purple_potion: "purple_potion",
    soft_wax: "soft_wax",
    hard_wax: "hard_wax",
    swirled_wax: "swirled_wax",
    caustic_wax: "caustic_wax",
    field_dice: "field_dice",
    smooth_dice: "smooth_dice",
    loaded_dice: "loaded_dice",
    super_smoothie: "super_smoothie",
    turpentine: "turpentine"
}

//everything the Wind Shrine takes. The names are windShrineDonationItems in game_data.py.
//Spirit Petals are left out: there are only three, and the task donates every hour
const windShrineIcons = {
    ant_pass: "../items/ant_pass",
    atomic_treat: "atomic_treat",
    basic_egg: "basic_egg",
    bitterberry: "bitterberry",
    blue_extract: "blue_extract",
    blueberry: "../items/blueberry",
    box_o_frogs: "box_o_frogs",
    caustic_wax: "caustic_wax",
    cloud_vial: "../items/cloud_vial",
    coconut: "../items/coconut",
    diamond_egg: "diamond_egg",
    enzymes: "enzymes",
    festive_bean: "festive_bean",
    field_dice: "field_dice",
    gifted_diamond_egg: "gifted_diamond_egg",
    gifted_gold_egg: "gifted_gold_egg",
    gifted_mythic_egg: "gifted_mythic_egg",
    gifted_silver_egg: "gifted_silver_egg",
    glitter: "glitter",
    glue: "glue",
    gold_egg: "gold_egg",
    gumdrops: "gumdrops",
    hard_wax: "hard_wax",
    honeysuckle: "honeysuckle",
    jelly_beans: "../items/jelly_beans",
    loaded_dice: "loaded_dice",
    magic_bean: "../items/magic_bean",
    marshmallow_bee: "marshmallow_bee",
    micro_converter: "micro_converter",
    moon_charm: "moon_charm",
    mythic_egg: "mythic_egg",
    neonberry: "neonberry",
    night_bell: "night_bell",
    oil: "oil",
    pineapple: "../items/pineapple",
    purple_potion: "purple_potion",
    red_extract: "red_extract",
    royal_jelly: "../items/royal_jelly",
    silver_egg: "silver_egg",
    smooth_dice: "smooth_dice",
    soft_wax: "soft_wax",
    star_egg: "star_egg",
    star_jelly: "star_jelly",
    star_treat: "star_treat",
    stinger: "../items/stinger",
    strawberry: "../items/strawberry",
    sunflower_seed: "../items/sunflower_seed",
    super_smoothie: "super_smoothie",
    swirled_wax: "swirled_wax",
    ticket: "../items/ticket",
    treat: "../items/treat",
    tropical_drink: "tropical_drink",
    turpentine: "turpentine",
    whirligig: "whirligig",
}

const fieldBoosterEmojis = {
    blue_booster: "🔵",
    red_booster: "🔴",
    mountain_booster: "⚪"
}

const stickerStackIcon = {
    sticker_stack: "sticker_stack"
}

const questGiverEmojis = {
    polar_bear_quest: "🐻‍❄️",
    brown_bear_quest: "🐻",
    honey_bee_quest: "🐝",
    bucko_bee_quest: "💙",
    riley_bee_quest: "❤️",
    black_bear_quest: "🐻",
    panda_bear_quest: "🐼",
    science_bear_quest: "🔬",
    mother_bear_quest: "🐻",
    onett_quest: "🧑‍💻",
    spirit_bear_quest: "👻"
}

const diceIcons = {
    field_dice: "field_dice",
    smooth_dice: "smooth_dice",
    loaded_dice: "loaded_dice"
}
