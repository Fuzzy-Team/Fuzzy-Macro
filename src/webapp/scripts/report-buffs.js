const reportBuffAssetPath = "/hourly-report-assets/";

window.hourlyReportUptimeBuffOptions = [
  { label: "Boost", value: "boost", image: `${reportBuffAssetPath}boost_buff.png` },
  { label: "Pine Tree Boost", value: "pine_tree_boost", image: `${reportBuffAssetPath}pine_tree_boost_buff.png` },
  { label: "Bamboo Boost", value: "bamboo_boost", image: `${reportBuffAssetPath}bamboo_boost_buff.png` },
  { label: "Blue Flower Boost", value: "blue_flower_boost", image: `${reportBuffAssetPath}blue_flower_boost_buff.png` },
  { label: "Haste", value: "haste", image: `${reportBuffAssetPath}haste_buff.png` },
  { label: "Focus", value: "focus", image: `${reportBuffAssetPath}focus_buff.png` },
  { label: "Bomb Combo", value: "bomb_combo", image: `${reportBuffAssetPath}bomb_combo_buff.png` },
  { label: "Balloon Aura", value: "balloon_aura", image: `${reportBuffAssetPath}balloon_aura_buff.png` },
  { label: "Inspire", value: "inspire", image: `${reportBuffAssetPath}inspire_buff.png` },
  { label: "Reindeer Fetch", value: "reindeerfetch", image: `${reportBuffAssetPath}reindeerfetch_buff.png` },
  { label: "Honey Mark", value: "honey_mark", image: `${reportBuffAssetPath}honey_mark_buff.png` },
  { label: "Pollen Mark", value: "pollen_mark", image: `${reportBuffAssetPath}pollen_mark_buff.png` },
  { label: "Festive Mark", value: "festive_mark", image: `${reportBuffAssetPath}festive_mark_buff.png` },
  { label: "Pop Star", value: "popstar", image: `${reportBuffAssetPath}popstar_buff.png` },
  { label: "Scorching Star", value: "scorching_star", image: `${reportBuffAssetPath}scorching_star_buff.png` },
  { label: "Gummy Star", value: "gummy_star", image: `${reportBuffAssetPath}gummy_star_buff.png` },
  { label: "Precision", value: "precision", image: `${reportBuffAssetPath}precision_buff.png` },
  { label: "Precise Mark", value: "precise_mark", image: `${reportBuffAssetPath}precise_mark_buff.png` },
  { label: "Flame Heat", value: "flame_heat", image: `${reportBuffAssetPath}flame_heat_buff.png` },
  { label: "Dark Heat", value: "dark_heat", image: `${reportBuffAssetPath}dark_heat_buff.png` },
  { label: "Flame Fuel", value: "flame_fuel", image: `${reportBuffAssetPath}flame_fuel_buff.png` },
  { label: "Melody", value: "melody", image: `${reportBuffAssetPath}melody_buff.png` },
  { label: "Bear Morph", value: "bear", image: `${reportBuffAssetPath}bear_buff.png` },
  { label: "Baby Love", value: "baby_love", image: `${reportBuffAssetPath}baby_love_buff.png` },
  { label: "Jelly Bean Share", value: "jb_share", image: `${reportBuffAssetPath}jb_share_buff.png` },
  { label: "Guiding Star", value: "guiding", image: `${reportBuffAssetPath}guiding_buff.png` },
  { label: "Mondo Chick", value: "mondo", image: `${reportBuffAssetPath}mondo_buff.png` },
  { label: "Balloon Blessing", value: "blessing", image: `${reportBuffAssetPath}blessing_buff.png` },
  { label: "Bloat", value: "bloat", image: `${reportBuffAssetPath}bloat_buff.png` },
  { label: "Tide Blessing", value: "tide_blessing", image: `${reportBuffAssetPath}tide_blessing_buff.png` },
  { label: "Wealth Clock", value: "wealth_clock", image: `${reportBuffAssetPath}wealth_clock_buff.png` },
  { label: "Puppy Love", value: "puppy_love", image: `${reportBuffAssetPath}puppy_love_buff.png` },
  { label: "Festive Blessing", value: "festive_blessing", image: `${reportBuffAssetPath}festive_blessing_buff.png` },
  { label: "Beesmas Cheer", value: "beesmas_cheer", image: `${reportBuffAssetPath}beesmas_cheer_buff.png` },
];

window.hourlyReportSideBuffOptions = [
  { label: "Tabby Love", value: "tabby_love", image: `${reportBuffAssetPath}tabby_love_buff.png` },
  { label: "Polar Power", value: "polar_power", image: `${reportBuffAssetPath}polar_power_buff.png` },
  { label: "Wealth Clock", value: "wealth_clock", image: `${reportBuffAssetPath}wealth_clock_buff.png` },
  { label: "Balloon Blessing", value: "blessing", image: `${reportBuffAssetPath}blessing_buff.png` },
  { label: "Bloat", value: "bloat", image: `${reportBuffAssetPath}bloat_buff.png` },
  { label: "Tide Blessing", value: "tide_blessing", image: `${reportBuffAssetPath}tide_blessing_buff.png` },
  { label: "Mondo Chick", value: "mondo", image: `${reportBuffAssetPath}mondo_buff.png` },
  { label: "Science Enhancement", value: "science_enhancement", image: `${reportBuffAssetPath}science_enhancement_buff.png` },
];

// The buffs a hotbar slot can wait for. The macro and the Hotbar Buff tool read these three off the buff bar.
window.hotbarBuffConditionOptions = ["scorching_star", "gummy_star", "popstar"].map((value) =>
  hourlyReportUptimeBuffOptions.find((option) => option.value === value)
);

window.buildHotbarBuffConditionsRow = (id) => `
  <div class="boost-hotbar-form-row boost-hotbar-buffs-row">
    <div class="boost-hotbar-form-copy">
      <label>Only When Buffs Are Active</label>
      <p>Wait until every picked buff is on the buff bar before using this slot. Leave all unpicked to ignore buffs. Roblox must be in front.</p>
    </div>
    ${buildInput(id, {
      name: "multicheck",
      variant: "report-buffs hotbar-buffs",
      data: hotbarBuffConditionOptions,
      triggerFunction: saveProfileTriggerFunction,
    })}
  </div>
`;
