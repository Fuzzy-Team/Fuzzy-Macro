"""Which settings belong to a preset and which to an account.

A preset is the farming plan and can be shared. An account is everything tied to one Roblox
account, hive and computer, and never leaves it in a shared file. Every setting with a default
must be listed here exactly once (tests/test_settings_split.py fails otherwise). A setting that
isn't listed is treated as an account setting, so it can't be shared by accident.

Each entry is a regular expression that has to match the whole setting name.
"""

import re

_BEARS = r"(polar_bear|brown_bear|black_bear|honey_bee|bucko_bee|riley_bee|panda_bear|science_bear|mother_bear|onett|spirit_bear|bee_bear)"
_MOBS = r"(ladybug|rhinobeetle|scorpion|mantis|spider|werewolf)"
_FIELDS = (r"(sunflower|dandelion|mushroom|blue_flower|clover|strawberry|spider|bamboo|pineapple|stump|cactus|pumpkin"
           r"|pine_tree|rose|mountain_top|pepper|coconut)")

PRESET = (
    # gathering
    r"fields(_enabled|_settings|_remembered)?", r"task_(rules|groups|priority_order)", r"cooldown_field",
    r"gather_boosted", r"walk_to_fields", r"pine_tree_fast_return", r"fast_return_paths", r"blue_hq_return",
    r"convert_balloon(_every|_min_blessing|_always_after)?", r"convert_(min|max)_(minutes|backpack)",
    r"max_convert_time", r"convert_timeout_behavior",
    # collect
    r"wealth_clock", r"(honey|blueberry|strawberry|royal_jelly|treat|ant_pass|robo_pass|glue|coconut)_dispenser",
    r"glue_dispenser_use_gumdrop_slot", r"buy_ant_pass", r"stockings", r"feast", r"gingerbread", r"samovar",
    r"snow_machine", r"lid_art", r"candles", r"gummy_beacon", r"wreath", r"honeystorm(_collect_tokens)?",
    r"fireflies", r"sticker_printer(_egg)?", r"wind_shrine(_item|_quantity)?",
    r"(mega_|extreme_|winter_)?memory_match", r"memory_match_rewards",
    r"memory_match_disabled_rewards(_normal|_mega|_extreme|_winter)?",
    # sprouts
    r"sprouts_(enable|max_beans|max_beans_per_gather|final_loot_seconds|pattern_width|field|preferred_tokens|ignored_tokens)",
    r"moon_sprouts_(enable|count)", r"sticker_sprout_(watch|gather_minutes)",
    # mobs and boosts
    r"mondo_buff(_interrupt_gathering|_damage|_wait|_loot|_hop)?", r"mondo_(prep_time|collect_token|loot_times)",
    r"stinger_(hunt|spider|cactus|rose|mountain_top|pepper)", r"ant_challenge", r"mob_target_sense",
    _MOBS, _MOBS + r"_(loot|loot_preferred_tokens|loot_ignored_tokens|min_kill_interval)", r"(ladybug|rhinobeetle|mantis)_fields", r"bug_run_ai_loot",
    r"stump_snail(_balloon_interval|_convert|_pattern|_max_kill_time)?",
    r"coconut_crab(_max_kill_time)?", r"king_beetle", r"tunnel_bear",
    r"(blue|red|mountain)_booster", r"boost_seperate", r"field_booster_glitter_extend_enabled",
    r"target_sense_(no_hits_until|hits_until|hit_wait|refresh_precision|build_flames|scorch_get_marks)",
    r"(stump|pine)_tap(_duration_mult)?",
    r"Auto_Field_Boost", r"AFB_(field|rebuff|limit_on|limit|dice|glitter|attempts|wait)", r"attempts",
    # quests and badges
    _BEARS + r"_quest(_gather_interrupt)?", r"petal_quest_gather_(mins|return)", r"ignore_petal_quests",
    r"quest_use_(jelly_beans|magic_beans|field_dice|cloud_vials|extracts)", r"quest_donate_wind_shrine",
    r"quest_(give_items|play_memory_match|scheduling|goo|feed_bees|stinger_hunt)",
    r"quest_(beesmas|only_beesmas|beesmas_off_tasks)",
    r"quest_progress_(watch|check_mode|check_seconds)", r"quest_objective_.+",
    r"(" + _FIELDS + r"|hive_hub|goo|honey)_badge",
    r"badge_(gather_until|gather_mins|gather_return|use_ai_gather|progress_watch)",
    # planters
    r"planters_(mode|mode_before_off|collect_loot|fast_paths)", r"manual_planters_(collect_every|collect_full|check)",
    r"planter_(timers_hold|rule_nectar|schedule_restart|drop_order|monthly_waxes|bonus_loot|drops_after_nectar)",
    r"planter_slot\d_(rule|schedule|hours|times)", r"cycle\d_\d_(planter|field|gather|glitter)",
    r"auto_planters_(collect_every|collect_full|collect_auto|check)",
    r"auto_(max_planters|degradation_weight|upkeep_nectars|preset)", r"auto_priority_\d_(nectar|min)",
    r"auto_field_" + _FIELDS, r"auto_planter_.+_field_" + _FIELDS,
    # what an alt farms during a boost
    r"tad_alt_gather_.+", r"tad_alt_(pine|bamboo|blue_flower)_pattern",
    r"tad_alt_(default_field|restart_delay|boost_duration|glitter_extend_enabled|glitter_fields|glitter_lead_seconds)",
    r"tad_alt_(buff_bar_boost|buff_state_sync)",
    # server hopping
    r"server_hop_(keep_hopping|limit|stop_at_night)",
)

ACCOUNT = (
    # hive and the items on the hotbar
    r"bees", r"movespeed", r"haste_compensation", r"(hive_number|hive_exclude_slot|preferred_hive_slot|hive_claim_method)",
    r"disable_tool_at_hive", r"(ai_token|blue_ai_token|badge_honey)_hive_color", r"sprinkler_(slot|type)",
    r"use_sprinkler_model_for_drift_compensation", r"(goo|glitter)_slot",
    r"AFB_slot[DG]", r"sprouts_magic_bean_slot", r"tad_alt_glitter_slot",
    r"hotbar\d_.+", r"hotbar_buff_tool_slot\d_.+",
    r"planter_hotbar_.+_slot", r"auto_planter_(?!.*_field_).+",
    r"gifted_vicious", r"stick_bug_amulet", r"icicles_beequip",
    # things that spend or replace the player's items
    r"blender_(enable|slots)", r"blender_(item|quantity|quantity_max|repeat|repeat_inf)_\d+", r"quest_blender_item",
    r"sticker_stack(_item|_keep|_interrupt_gathering)?", r"(king_beetle|stump_snail)_amulet",
    # alts and account role
    r"macro_mode", r"account_role", r"tad_alt_sync_enabled", r"tad_alt_\d_(enabled|webhook)",
    r"alt_material_webhook_id", r"alt_mode_field(_pending)?", r"field_alt_(webhook|move|move_time)",
    r"main_boosted_field(_time)?", r"pattern_sync_.+",
    # Discord, webhooks, server links
    r"webhook_link", r"webhook_time_format", r"enable_webhook", r"send_screenshot", r"route_.+", r"ping_.+",
    r"discord_.+", r"(fallback_)?private_server_link(_\d)?", r"hive_hub_private_server",
    r"server_finder_.+", r"enable_stream", r"stream_resolution", r"pin_stream_url", r"emergency_balloon_mins",
    # running, rejoining and safety
    r"roblox_version", r"always_rejoin", r"rejoin_(schedule_type|at_time|timezone|every|attempts)", r"auto_stop_after",
    r"inactive_honey_(reset|timeout)", r"full_bag_(timeout|wait)", r"blocked_walk_check", r"wait_for_bees_after_death",
    r"pause_when_unfocused(_limit)?", r"cannon_hive_resync_attempts", r"max_cannon_attempts", r"convert_wait",
    r"convert_exact_honey",
    # this computer and the app
    r"use_1080p_virtual_display", r"virtual_display_resolution", r"inference_backend", r"max_model_fps",
    r"ai_detection_overlay", r"blooms_ai_model", r"beesmas_override", r"hidden_patterns", r"show_disabled_patterns",
    r"compare_patterns(_mode|_candidates)?", r"(start|stop|pause|alt_material|autoclicker)_keybind",
    r"hotbar_buff_start_keybind", r"auto_gifted_basic_bee_.+", r"autoclicker_(interval_ms|start_delay_seconds)",
    r"ssa_roller_settings", r"alarms", r"item_monitor", r"only_send_hourly_report", r"hourly_report_.+",
    r"live_gather_report(_interval)?", r"gui_.+", r"font_scale", r"top_nav", r"mini_window_on_top", r"hide_on_run",
    r"update_channel", r"auto_update_check_disabled", r"boost_tracker_on_top", r"buff_sound(_gummyball|_tone|_volume)?",
    r"stream_(fps|max_width|quality|ai_detections)", r"report_history_(sessions|hours)",
)

_PRESET = re.compile("|".join(f"(?:{pattern})" for pattern in PRESET))


def is_preset_setting(key):
    return _PRESET.fullmatch(str(key)) is not None
