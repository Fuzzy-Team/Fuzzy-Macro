// Icons for the AI token rows. Items without art get their first letter.
const TOKEN_ICONS = {
  "Activated Target": "activatedprecisetarget",
  "Unactivated Target": "target_practice",
  "Fully Collected Target": "target_practice",
  "Target Practice Token": "target_practice",
  "Baby Love": "baby_love_token",
  "Black Bear Morph": "bear_morph",
  "Brown Bear Morph": "bear_morph",
  "Mother Bear Morph": "bear_morph",
  "Panda Bear Morph": "bear_morph",
  "Polar Bear Morph": "bear_morph",
  "Science Bear Morph": "bear_morph",
  "Blue Bomb Sync": "blue_bomb_sync_token",
  "Red Bomb Sync": "red_bomb_sync_token",
  "Bomb": "buzz_bomb_token",
  "Blue Boost": "blue_boost_token",
  "Red Boost": "red_boost_token",
  "White Boost": "white_boost_token",
  "Blueberry": "blueberry",
  "Coconut": "coconut",
  "ComboCoconut": "combo_coconut",
  "Falling Star": "star_shower",
  "Festive Gift Token": "festive_gift_token",
  "Festive Mark Token": "festive_mark_token",
  "Festive Mark Station": "festive_mark_token",
  "Fetch": "fetch_token",
  "TennisBall": "fetch_token",
  "Focus": "focus_token",
  "Fuzz Bombs Token": "fuzz_bombs_token",
  "Glitch Token": "glitch_token",
  "Gumdrop Barrage": "gumdrop_barrage_token",
  "Haste": "haste_token",
  "Honey Mark Token": "honey_mark_token",
  "Honey Mark Station": "honey_mark_buff",
  "Honey Token": "honeytoken",
  "Inflate Balloons": "inflate_balloon_token",
  "Inspire Token": "inspire",
  "Jelly Bean": "jelly_beans",
  "Melody": "melody",
  "Pineapple": "pineapple",
  "Pollen Mark Token": "pollen_mark_token",
  "Pollen Mark Station": "pollen_mark",
  "Rage Token": "rage_token",
  "Scratch": "scratchtoken",
  "Snowflake": "snowflake",
  "Strawberry": "strawberry",
  "Summon Frog Token": "summon_frog_token",
  "Sunflower Seed": "sunflower_seed",
  "Surprise Party": "surprise_party_token",
  "Tabby Love": "tabby_love",
  "Tornado": "tornado_token",
  "Treat": "treat",
  "Beamstorm": "beamstorm_token",
  "Beesmas Cheer Token": "beesmas_cheer_token",
  "Bloom": "bloom",
  "Festive Blessing Token": "festive_blessing_token",
  "Flame Fuel": "flame_fuel_token",
  "Glob": "glob_token",
  "Precise Mark Station": "precise_mark",
  "Precise Mark Target": "precisemark",
  "Impale": "impale_token",
  "Inferno Token": "inferno_token",
  "Map Corruption": "map_corruption_token",
  "Mark Surge Token": "mark_surge_token",
  "Mind Hack": "mind_hack_token",
  "Pollen Haze": "pollen_haze_token",
  "Pulse": "pulse",
  "Puppy Love": "puppy_love_token",
  "Rain Cloud": "rain_cloud_token",
  "Smiley": "smile_token",
  "Snowglobe Shake": "snowglobe_shake_token",
  "Token Link": "token_link_token",
  "Triangulate Token": "triangulate_token",
};

function itemIcon(icons, key, label) {
  const file = icons[key];
  const ch = String(label || "").charAt(0);
  const safeCh = typeof escapeHtml === "function"
    ? escapeHtml(ch)
    : ch.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  return file
    ? `<img class="item-icon" src="assets/items/${file}.png" alt="" draggable="false">`
    : `<span class="item-icon item-icon-letter" aria-hidden="true">${safeCh}</span>`;
}

// duped tokens share the art of the original
function tokenIcon(name) {
  const original = name.replace(/^Duped /, "");
  return itemIcon(TOKEN_ICONS, original, original);
}
